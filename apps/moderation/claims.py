"""Заявки «это я»: владелец карточки, подача и состояние.

Правило «можно ли подать заявку» и «можно ли её подтвердить» должно
жить в одном месте: страница человека, POST-представление, очередь и
сервис решения спрашивают эти функции. Разойдись они — кнопка была бы
видна, а POST отвечал отказом, или очередь подтверждала бы заявку,
которую сервис уже не принимает.

Модели `accounts` и `catalog` достаются через `get_user_model()` и
`apps.get_model()` внутри функций: импорт на уровне модуля дал бы
зависимость `moderation` → `catalog`/`accounts` и риск цикла (то же
правило, что в `people.py`).
"""

from dataclasses import dataclass
from datetime import datetime

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.urls import reverse
from django.utils.translation import gettext_lazy as _

from apps.core.shortcuts import paginate
from apps.moderation.models import PersonClaim, PersonClaimStatus

# Порция очереди заявок: та же, что у людей и черновиков, — модератор
# смотрит с телефона.
CLAIMS_PAGE_SIZE = 12

# Ключи состояния для шаблона. Шаблон печатает готовые поля и ничего
# не сравнивает с моделью — то же правило, что у `Photo.upload_state`.
STATE_AVAILABLE = "available"
STATE_PENDING = "pending"
STATE_REJECTED = "rejected"
STATE_NONE = "none"


def person_has_owner(person) -> bool:
    """Занята ли карточка: флаг «это я» или живая связь с аккаунтом.

    `is_claimed` без связи (ручная правка в админке, битые данные) тоже
    считается занятостью: ошибка в сторону «не даём подать» исправляется
    модератором, обратная — утечкой прав.
    """
    if person.is_claimed:
        return True
    return get_user_model().objects.filter(person=person).exists()


def open_claim_for(user, person):
    """Открытая заявка этой пары или `None`."""
    user_id = getattr(user, "pk", None)
    if user_id is None:
        return None
    return PersonClaim.objects.filter(
        user_id=user_id, person=person, status=PersonClaimStatus.NEW
    ).first()


def latest_claim_for(user, person):
    """Последняя заявка пары: по ней видно причину отклонения."""
    user_id = getattr(user, "pk", None)
    if user_id is None:
        return None
    return (
        PersonClaim.objects.filter(user_id=user_id, person=person)
        .order_by("-created_at", "-pk")
        .first()
    )


def is_claimable(user, person) -> bool:
    """Может ли пользователь подать заявку на эту карточку.

    Одна карточка на аккаунт (решение № 11), заявка — только на
    опубликованную карточку: подтверждение связи со скрытой обошло бы
    решение модератора.
    """
    if user is None or not user.is_authenticated:
        return False
    if user.is_anonymized:
        return False
    if user.person_id is not None:
        return False
    if not person.is_published:
        return False
    if person_has_owner(person):
        return False
    return open_claim_for(user, person) is None


def submit_claim(user, person, message=""):
    """Создать заявку или вернуть `None`, если подать нельзя.

    Гонка двух вкладок упирается в частичный `UniqueConstraint`: в этом
    случае возвращаем уже существующую открытую заявку, а не роняем
    запрос. Возврат существующей, а не `None`: заявка в базе есть, и
    представление не должно говорить человеку «не удалось».

    Обязательность сообщения проверяет форма `ClaimForm`, а не сервис:
    пустую заявку представление просто не создаст. Здесь строка только
    обрезается по краям, как причина отклонения.
    """
    if not is_claimable(user, person):
        return None
    try:
        with transaction.atomic():
            return PersonClaim.objects.create(
                user=user, person=person, message=message.strip()
            )
    except IntegrityError:
        return open_claim_for(user, person)


def claim_blocker(claim) -> str | None:
    """Причина, по которой заявку нельзя подтвердить, или `None`.

    Проверяется заново в момент решения: пока заявка ждала, заявитель мог
    получить другую карточку, а карточку мог занять другой аккаунт.
    Очередь показывает готовый текст, сервис решения повторяет проверку.
    """
    applicant = claim.user
    if applicant is None:
        return str(_("Заявитель не найден."))
    if not applicant.is_active or applicant.is_anonymized:
        return str(_("Аккаунт заявителя недоступен."))
    if applicant.person_id is not None:
        return str(_("У заявителя уже есть карточка."))

    person = claim.person
    if not person.is_published:
        return str(_("Карточка не опубликована."))
    if person_has_owner(person) and person.owner_user != applicant:
        return str(_("Карточка уже принадлежит другому аккаунту."))
    return None


@dataclass(frozen=True)
class ClaimState:
    """Состояние заявки на странице человека с готовыми подписями."""

    key: str
    message: str
    reason: str
    can_submit: bool
    action_url: str


def _action_url(person) -> str:
    """Адрес POST заявки. Строится от страницы человека: маршрут заявки
    появится отдельным шагом, а правило адреса не должно зависеть от
    порядка реализации шагов.
    """
    return f"{person.get_absolute_url()}claim/"


def _state_none() -> ClaimState:
    return ClaimState(STATE_NONE, "", "", False, "")


def claim_state_for(user, person) -> ClaimState:
    """Что показать на странице человека вместо кнопки «Это я».

    Порядок проверок задаёт приоритет: открытая заявка важнее занятости
    карточки (её всё равно разберёт модератор), а занятость и черновик
    важнее прежнего отклонения — подать заново на такую карточку нельзя.
    """
    if user is None or not user.is_authenticated or user.is_anonymized:
        return _state_none()
    if user.person_id is not None:
        # Своя карточка и чужая карточка у аккаунта — оба случая «нельзя».
        return _state_none()

    latest = latest_claim_for(user, person)
    if latest is not None and latest.status == PersonClaimStatus.NEW:
        return ClaimState(
            STATE_PENDING, str(_("Заявка на рассмотрении")), "", False, ""
        )
    if person_has_owner(person):
        return _state_none()
    if not person.is_published:
        return _state_none()
    if latest is not None and latest.status == PersonClaimStatus.REJECTED:
        return ClaimState(
            STATE_REJECTED,
            str(_("Заявка отклонена")),
            latest.reason,
            True,
            _action_url(person),
        )
    return ClaimState(STATE_AVAILABLE, "", "", True, _action_url(person))


def owner_label(user, person) -> str:
    """Метка владельца в шапке карточки.

    Владельцу показываем подтверждение, остальным — нейтральную подпись,
    и только когда связь действительно жива: `is_claimed` без аккаунта
    (ручная правка в админке) не повод говорить о владельце. Импорт
    правила локальный: `moderation` не тянет `catalog` на уровне модуля.
    """
    if not person.is_claimed or person.owner_user is None:
        return ""
    from apps.catalog.person_rules import is_person_owner

    if is_person_owner(user, person):
        return str(_("Это я — подтверждено модератором"))
    return str(_("Карточку ведёт сам человек"))


def is_own_claim(claim, user) -> bool:
    """Подал ли заявку этот модератор. Свою решает другой человек.

    Аноним «своим» не считается: у заявки без заявителя пустые поля
    совпали бы, и она стала бы недоступна модератору.
    """
    user_id = getattr(user, "pk", None)
    if user_id is None:
        return False
    return claim.user_id == user_id


def is_open_claim(claim) -> bool:
    """Ждёт ли заявка решения — одно правило для списка и действия."""
    return claim.status == PersonClaimStatus.NEW


def open_claims():
    """Все открытые заявки, старые сверху.

    Фильтра по видам спорта нет: у человека вида спорта нет и быть не
    может (инвариант № 1), поэтому очередь общая для всех модераторов.
    """
    return (
        PersonClaim.objects.filter(status=PersonClaimStatus.NEW)
        .select_related("person", "user")
        .order_by("created_at", "pk")
    )


def pending_claims(user):
    """Открытые заявки для списка, без своих.

    Своих исключаем через `Q(user__isnull=True) | ~Q(...)`:
    `exclude(user=user)` выбросил бы и заявки без заявителя, потому что
    сравнение с `NULL` не бывает истинным.
    """
    qs = open_claims()
    user_id = getattr(user, "pk", None)
    if user_id is not None:
        qs = qs.filter(Q(user__isnull=True) | ~Q(user_id=user_id))
    return qs


def claim_applicant_label(claim) -> str:
    """Подпись заявителя для очереди модератора.

    `display_name` или email: страница очереди закрыта ролью и `noindex`,
    а модератору нужно отличать людей между собой.
    """
    applicant = claim.user
    if applicant is None:
        return str(_("заявитель неизвестен"))
    return applicant.display_name or applicant.email


@dataclass(frozen=True)
class ClaimCard:
    """Карточка заявки с готовыми полями для шаблона.

    Шаблон печатает значения и ничего не сравнивает — то же правило,
    что у `PersonCard` и `QueueCard`. `blocker` — готовая причина, по
    которой подтвердить нельзя; она же вторая линия защиты в сервисе.
    """

    pk: int
    name: str
    last_name: str
    applicant: str
    created_at: datetime
    person_url: str | None
    edit_url: str
    blocker: str


def _person_url(person) -> str | None:
    """Ссылка на карточку только у живого опубликованного человека.

    Черновик отдаёт 404 посторонним, удалённый — всем, а слитый уводит
    на канон; модератор попал бы не туда, куда ведёт подпись. Правку
    при этом открывает `edit_url`: она и есть рабочая ссылка для черновика.
    """
    if person.is_published and not person.is_deleted and not person.merged_into_id:
        return person.get_absolute_url()
    return None


def build_card(claim) -> ClaimCard:
    """Карточка заявки: имя, заявитель, ссылки и причина блокировки."""
    person = claim.person
    return ClaimCard(
        pk=claim.pk,
        name=person.public_name,
        last_name=person.last_name,
        applicant=claim_applicant_label(claim),
        created_at=claim.created_at,
        person_url=_person_url(person),
        edit_url=reverse("catalog:person_update", args=[person.slug]),
        blocker=claim_blocker(claim) or "",
    )


def claims_page(user, request):
    """Страница очереди заявок: `(page_obj, cards)` со старых заявок."""
    qs = pending_claims(user)
    page_obj = paginate(request, qs, CLAIMS_PAGE_SIZE)
    cards = [build_card(claim) for claim in page_obj.object_list]
    return page_obj, cards
