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

from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.exceptions import ObjectDoesNotExist
from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.urls import reverse
from django.utils.translation import gettext_lazy as _

from apps.core.models import Status
from apps.core.shortcuts import paginate
from apps.moderation import users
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

    Обратное `OneToOne` вместо отдельного `exists()`: связь уникальна,
    а `select_related("person__user")` в очереди тогда даёт ответ без
    запроса на каждую карточку.
    """
    if person.is_claimed:
        return True
    try:
        return person.user is not None
    except ObjectDoesNotExist:
        return False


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


def _card_claimable(person) -> bool:
    """Можно ли заявить карточку по её состоянию.

    Черновик разрешён: подтверждение заявки и публикация карточки — одно
    решение. Скрытую и отклонённую заявить нельзя — это решение
    модератора, а удалённую и слитую — их просто нет.
    """
    if person.is_deleted:
        return False
    return person.status in (Status.DRAFT, Status.PUBLISHED)


def _claimant_allowed(user) -> bool:
    """Вошедший, не анонимизированный и без своей карточки.

    Одна карточка на аккаунт (решение № 11): это первая половина правила
    `is_claimable()`, общая с `can_claim_new_person()`.
    """
    if user is None or not user.is_authenticated:
        return False
    if user.is_anonymized:
        return False
    return user.person_id is None


def can_claim_new_person(user) -> bool:
    """Может ли пользователь, заводя человека, сразу подать заявку «Это я».

    Нужен кнопке «Это я» в форме нового человека: карточки ещё нет,
    и `is_claimable()` не применить. Состояние самой карточки проверяется
    после создания через `is_claimable()`.
    """
    return _claimant_allowed(user)


def is_claimable(user, person) -> bool:
    """Может ли пользователь подать заявку на эту карточку.

    Одна карточка на аккаунт (решение № 11); заявка — на черновик или
    опубликованную карточку, но не на скрытую, отклонённую, удалённую
    или слитую. Видимость черновика проверяет представление
    (`get_visible_or_404`), а не эта функция: она отвечает только на
    вопрос «можно ли заявить».
    """
    if not _claimant_allowed(user):
        return False
    if not _card_claimable(person):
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
    if person.is_deleted:
        return str(_("Карточка удалена."))
    if person.status == Status.HIDDEN:
        return str(_("Карточка скрыта модератором."))
    if person.status == Status.REJECTED:
        return str(_("Карточка отклонена."))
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
    карточки (её всё равно разберёт модератор), а занятость и состояние
    карточки важнее прежнего отклонения — подать заново на такую карточку
    нельзя.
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
    if not _card_claimable(person):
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
        .select_related("person", "person__user", "user")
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

    Данные заявителя (email, дата регистрации, подтверждение email,
    счётчики активности) нужны модератору для решения: он может написать
    человеку и посмотреть его вклад в архив.
    """

    pk: int
    name: str
    last_name: str
    applicant: str
    created_at: datetime
    person_url: str | None
    edit_url: str
    blocker: str
    applicant_url: str
    applicant_email: str
    applicant_email_url: str
    applicant_joined: datetime | None
    applicant_email_status: str
    applicant_activity: str
    message_text: str
    draft_note: str


def claim_page_note(person) -> str:
    """Уведомление на странице подтверждения заявки.

    Для черновика заявитель должен знать, что карточка ещё не
    опубликована и её опубликует подтверждение заявки.
    """
    if person.status == Status.DRAFT:
        return str(
            _(
                "Карточка ещё не опубликована: модератор опубликует её "
                "вместе с подтверждением заявки."
            )
        )
    return ""


def _person_url(person) -> str | None:
    """Ссылка на карточку только у живого опубликованного человека.

    Черновик отдаёт 404 посторонним, удалённый — всем, а слитый уводит
    на канон; модератор попал бы не туда, куда ведёт подпись. Правку
    при этом открывает `edit_url`: она и есть рабочая ссылка для черновика.
    """
    if person.is_published and not person.is_deleted and not person.merged_into_id:
        return person.get_absolute_url()
    return None


def _activity_counts(model_name, field, user_ids) -> dict[int, int]:
    """Счётчики объектов пользователя одним запросом на показатель.

    `field` — имя FK на пользователя; выборка по `*_id__in`, поэтому
    число запросов не растёт с числом заявок в порции.
    """
    ids = list(user_ids)
    if not ids:
        return {}
    model = apps.get_model(model_name)
    rows = (
        model.objects.filter(**{f"{field}__in": ids})
        .values(field)
        .annotate(total=Count("pk"))
    )
    return {row[field]: row["total"] for row in rows}


def build_cards(claims_list) -> list[ClaimCard]:
    """Карточки заявок; данные заявителей собираются пачкой.

    Активность и подтверждение email берутся одним запросом на показатель
    на всю порцию: очередь модератора не должна расти числом запросов
    с числом заявок.
    """
    claim_list = list(claims_list)
    user_ids = {claim.user_id for claim in claim_list if claim.user_id is not None}
    User = get_user_model()
    applicants = {user.pk: user for user in User.objects.filter(pk__in=user_ids)}
    email_statuses = users.email_statuses(user_ids)
    photo_counts = _activity_counts("photos.Photo", "uploaded_by", user_ids)
    comment_counts = _activity_counts("comments.Comment", "author", user_ids)

    cards = []
    for claim in claim_list:
        applicant = applicants.get(claim.user_id)
        person = claim.person
        if applicant is None:
            applicant_label = claim_applicant_label(claim)
            applicant_url = ""
            applicant_email = ""
            applicant_email_url = ""
            applicant_joined = None
            email_status = ""
            activity = ""
        else:
            applicant_label = applicant.display_name or applicant.email
            applicant_url = users.account_url(applicant)
            email = "" if applicant.is_anonymized else applicant.email
            applicant_email = email
            applicant_email_url = f"mailto:{email}" if email else ""
            applicant_joined = applicant.date_joined
            if applicant.is_anonymized:
                email_status = str(_("Аккаунт удалён"))
            else:
                email_status = email_statuses.get(applicant.pk, "")
            activity = str(_("Фото: %(photos)d · Комментариев: %(comments)d")) % {
                "photos": photo_counts.get(applicant.pk, 0),
                "comments": comment_counts.get(applicant.pk, 0),
            }
        cards.append(
            ClaimCard(
                pk=claim.pk,
                name=person.public_name,
                last_name=person.last_name,
                applicant=applicant_label,
                created_at=claim.created_at,
                person_url=_person_url(person),
                edit_url=reverse("catalog:person_update", args=[person.slug]),
                blocker=claim_blocker(claim) or "",
                applicant_url=applicant_url,
                applicant_email=applicant_email,
                applicant_email_url=applicant_email_url,
                applicant_joined=applicant_joined,
                applicant_email_status=email_status,
                applicant_activity=activity,
                message_text=claim.message or str(_("Заявитель не оставил пояснения.")),
                draft_note=(
                    str(_("Черновик: подтверждение опубликует карточку."))
                    if person.status == Status.DRAFT
                    else ""
                ),
            )
        )
    return cards


def claims_page(user, request):
    """Страница очереди заявок: `(page_obj, cards)` со старых заявок."""
    qs = pending_claims(user)
    page_obj = paginate(request, qs, CLAIMS_PAGE_SIZE)
    cards = build_cards(page_obj.object_list)
    return page_obj, cards
