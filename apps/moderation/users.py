"""Служебная страница аккаунта: правила видимости и сборка данных.

Страница закрыта ролью, а не областью: у пользователя нет вида спорта.
Но фото и объекты пользователя показываются с учётом области модератора:
чужой черновик не должен раскрываться через страницу аккаунта. Правило
видимости живёт здесь, а не в представлении и не в шаблоне, — иначе
счётчик и список разошлись бы, и страница показала бы число объектов,
которых не показывает.

Модели `accounts`, `catalog`, `photos` и `comments` достаются через
`apps.get_model()` и `get_user_model()` внутри функций: импорт на уровне
модуля дал бы зависимость `moderation` → `catalog`/`photos` и риск цикла
(то же правило, что в `queue.py` и `claims.py`).
"""

from dataclasses import dataclass
from datetime import datetime

from django.apps import apps
from django.contrib.admin.models import CHANGE, LogEntry
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count, Q
from django.urls import reverse
from django.utils.translation import gettext_lazy as _

from apps.accounts.models import UserRole
from apps.core.models import Status
from apps.moderation.reports import targets_for

# Последние объекты в каждом списке страницы аккаунта. Страница служебная:
# модератору нужен обзор вклада, а не полный архив пользователя.
LIST_LIMIT = 10

# Длина текста комментария в строке списка: длинный текст растянет строку
# на телефоне, а полный текст модератор откроет по ссылке на цель.
COMMENT_TEXT_LIMIT = 200


def account_url(user) -> str:
    """Адрес служебной страницы аккаунта или пустая строка.

    Одна точка правила для очередей, публичных страниц и админки.
    Анонимизированному аккаунту ссылка не нужна: страница показала бы
    «Аккаунт удалён» и не дала бы модератору ничего.
    """
    if user is None or user.is_anonymized:
        return ""
    return reverse("moderation:user_detail", args=[user.pk])


def moderator_account_url(request, author) -> str:
    """Ссылка на аккаунт для публичной страницы: только модератору.

    Обычный пользователь и гость получают пустую строку без обращения
    к базе: аккаунт приватный, а email видит только модератор.
    """
    if author is None:
        return ""
    user = getattr(request, "user", None)
    if user is None or not getattr(user, "is_authenticated", False):
        return ""
    if not user.is_moderator:
        return ""
    return account_url(author)


def _PhotoModel():
    return apps.get_model("photos.Photo")


def _CommentModel():
    return apps.get_model("comments.Comment")


def _TeamModel():
    return apps.get_model("catalog.Team")


def _EventModel():
    return apps.get_model("catalog.Event")


def _PersonModel():
    return apps.get_model("catalog.Person")


def email_status(user, verified=None) -> str:
    """Подпись подтверждения email. Анонимизированный аккаунт без адреса.

    `verified` передаётся, когда подписи собираются пачкой: иначе запрос
    за `EmailAddress` шёл бы на каждую строку.
    """
    if user.is_anonymized:
        return str(_("Аккаунт удалён"))
    if verified is None:
        from allauth.account.models import EmailAddress

        verified = EmailAddress.objects.filter(user=user, verified=True).exists()
    return str(_("email подтверждён") if verified else _("email не подтверждён"))


def email_statuses(user_ids) -> dict[int, str]:
    """Подписи подтверждения email для списка пользователей пачкой.

    Один запрос на всех: страница очереди заявок не должна расти числом
    запросов вместе с порцией.
    """
    from allauth.account.models import EmailAddress

    ids = list(user_ids)
    if not ids:
        return {}
    verified_ids = set(
        EmailAddress.objects.filter(user_id__in=ids, verified=True).values_list(
            "user_id", flat=True
        )
    )
    return {
        user_id: (
            str(_("email подтверждён"))
            if user_id in verified_ids
            else str(_("email не подтверждён"))
        )
        for user_id in ids
    }


def account_status(user) -> str:
    """Состояние аккаунта: удалён, отключён или активен."""
    if user.is_anonymized:
        return str(_("Аккаунт удалён"))
    if not user.is_active:
        return str(_("Отключён"))
    return str(_("Активен"))


def role_label(user) -> str:
    """Роль пользователя для служебной страницы."""
    if user.is_superuser:
        return str(_("суперадминистратор"))
    return str(user.get_role_display())


def scope_label(user) -> str:
    """Область модератора: «все виды спорта», «—» или список названий."""
    if user.is_superuser or user.role == UserRole.ADMIN:
        return str(_("все виды спорта"))
    if user.role != UserRole.MODERATOR:
        # У обычного пользователя области нет по определению: лишний
        # запрос к M2M на каждой странице аккаунта не нужен.
        return "—"
    names = [sport.name for sport in user.moderated_sports.all()]
    if not names:
        return "—"
    return ", ".join(names)


def _visible_photos_qs(user, moderator):
    """Фото пользователя, которые модератор вправе видеть.

    Администратор и суперадмин видят всё. Модератор без области — только
    опубликованное и не удалённое: чужой черновик не раскрывается.
    Модератор области видит ещё и свои виды спорта целиком, включая
    черновики, скрытое и удалённое — решение по ним принимает он.
    """
    photos = _PhotoModel().objects.filter(uploaded_by=user)
    sport_ids = moderator.moderated_sport_ids()
    if sport_ids is None:
        return photos
    public = Q(
        status=Status.PUBLISHED,
        deleted_at__isnull=True,
        merged_into__isnull=True,
    )
    if not sport_ids:
        return photos.filter(public)
    return photos.filter(public | Q(sport_id__in=sport_ids))


def _photo_status(photo) -> str:
    if photo.merged_into_id:
        return str(_("Слито"))
    if photo.is_deleted:
        return str(_("Удалено"))
    return str(photo.get_status_display())


def _edit_url(obj) -> str:
    """Адрес правки объекта по типу модели. Неизвестный тип — пусто."""
    model = obj._meta.model_name
    if model == "photo":
        return reverse("photos:photo_edit", args=[obj.pk])
    if model == "team":
        return reverse("catalog:team_update", args=[obj.slug])
    if model == "event":
        return reverse("catalog:event_update", args=[obj.slug])
    if model == "person":
        return reverse("catalog:person_update", args=[obj.slug])
    return ""


def _object_title(obj) -> str:
    """Подпись объекта: у фото — подпись, у остальных — название."""
    if obj._meta.model_name == "photo":
        return obj.display_caption or str(_("Фотография"))
    title = getattr(obj, "title", "")
    if title:
        return title
    return str(obj)


def _object_fields(obj, moderator) -> tuple[str, str, str]:
    """Заголовок, адрес и пометка объекта для строки списка.

    Ссылка ведёт на публичную страницу у опубликованного живого объекта
    и на правку у неопубликованного, если модератор вправе его видеть.
    Удалённый и слитый объект остаётся текстом с пометкой: ссылка вела бы
    в тупик.
    """
    if obj is None:
        return str(_("объект недоступен")), "", ""
    title = _object_title(obj)
    if getattr(obj, "is_deleted", False) or getattr(obj, "merged_into_id", None):
        return title, "", str(_("объект удалён"))
    if getattr(obj, "is_published", False):
        try:
            return title, obj.get_absolute_url(), ""
        except Exception:
            # Чужой метод адреса может упасть на неполных данных: строка
            # без ссылки лучше страницы с ошибкой.
            return title, "", ""
    if moderator is not None and moderator.can_moderate(obj):
        return title, _edit_url(obj), ""
    return title, "", ""


@dataclass(frozen=True)
class PhotoRow:
    title: str
    status: str
    url: str
    created_at: datetime


@dataclass(frozen=True)
class CommentRow:
    text: str
    status: str
    target_title: str
    target_url: str
    target_note: str
    created_at: datetime


@dataclass(frozen=True)
class ClaimRow:
    person_name: str
    last_name: str
    person_url: str
    status: str
    created_at: datetime
    decided_at: datetime | None
    decided_by: str
    reason: str


@dataclass(frozen=True)
class ReportRow:
    reason: str
    status: str
    target_title: str
    target_url: str
    target_note: str
    created_at: datetime


@dataclass(frozen=True)
class TeamRow:
    name: str
    status: str
    url: str
    created_at: datetime


@dataclass(frozen=True)
class EventRow:
    name: str
    status: str
    url: str
    created_at: datetime


@dataclass(frozen=True)
class UserSummary:
    """Сводка аккаунта с готовыми подписями и счётчиками."""

    pk: int
    display_name: str
    email: str
    email_url: str
    joined: datetime
    email_status: str
    account_status: str
    role_label: str
    is_trusted: bool
    scope_label: str
    person_name: str
    person_url: str
    claims_total: int
    photos_total: int
    photos_published: int
    comments_total: int
    reports_total: int
    teams_total: int
    events_total: int


@dataclass(frozen=True)
class AccountCard:
    """Вся страница аккаунта: сводка и последние списки."""

    summary: UserSummary
    claims: tuple[ClaimRow, ...]
    photos: tuple[PhotoRow, ...]
    comments: tuple[CommentRow, ...]
    reports: tuple[ReportRow, ...]
    teams: tuple[TeamRow, ...]
    events: tuple[EventRow, ...]


def _display_name(user) -> str:
    if user.is_anonymized:
        return str(_("Удалённый пользователь"))
    return user.display_name or user.email


def _person_fields(person) -> tuple[str, str]:
    if person is None:
        return "", ""
    url = ""
    if person.is_published and not person.is_deleted and not person.merged_into_id:
        url = person.get_absolute_url()
    return person.public_name, url


def user_summary(user, moderator=None) -> UserSummary:
    """Сводка аккаунта без списков.

    `moderator=None` — счётчики фото без фильтра области: так сводку
    использует карточка заявки, где заявитель ещё не связан с архивом.
    """
    if moderator is None:
        photos = _PhotoModel().objects.filter(uploaded_by=user)
    else:
        photos = _visible_photos_qs(user, moderator)
    photo_counts = photos.aggregate(
        total=Count("pk"),
        published=Count(
            "pk",
            filter=Q(
                status=Status.PUBLISHED,
                deleted_at__isnull=True,
                merged_into__isnull=True,
            ),
        ),
    )
    person_name, person_url = _person_fields(user.person)
    email = "" if user.is_anonymized else user.email
    return UserSummary(
        pk=user.pk,
        display_name=_display_name(user),
        email=email,
        email_url=f"mailto:{email}" if email else "",
        joined=user.date_joined,
        email_status=email_status(user),
        account_status=account_status(user),
        role_label=role_label(user),
        is_trusted=user.is_trusted,
        scope_label=scope_label(user),
        person_name=person_name,
        person_url=person_url,
        claims_total=user.person_claims.count(),
        photos_total=photo_counts["total"],
        photos_published=photo_counts["published"],
        comments_total=_CommentModel().objects.filter(author=user).count(),
        reports_total=user.reports.count(),
        teams_total=_TeamModel().objects.filter(created_by=user).count(),
        events_total=_EventModel().objects.filter(created_by=user).count(),
    )


def _photo_row(photo, moderator) -> PhotoRow:
    if photo.is_deleted or photo.merged_into_id:
        url = ""
    elif photo.is_public:
        url = photo.get_absolute_url()
    elif moderator.can_moderate(photo):
        url = reverse("photos:photo_edit", args=[photo.pk])
    else:
        url = ""
    return PhotoRow(
        title=photo.display_caption or str(_("Без подписи")),
        status=_photo_status(photo),
        url=url,
        created_at=photo.created_at,
    )


def _comment_row(comment, target, moderator) -> CommentRow:
    text = comment.text
    if len(text) > COMMENT_TEXT_LIMIT:
        text = text[: COMMENT_TEXT_LIMIT - 1].rstrip() + "…"
    title, url, note = _object_fields(target, moderator)
    return CommentRow(
        text=text,
        status=str(comment.get_status_display()),
        target_title=title,
        target_url=url,
        target_note=note,
        created_at=comment.created_at,
    )


def _claim_row(claim) -> ClaimRow:
    person = claim.person
    person_url = ""
    if person.is_published and not person.is_deleted and not person.merged_into_id:
        person_url = person.get_absolute_url()
    decided_by = claim.decided_by
    if decided_by is not None:
        decided_by_label = decided_by.display_name or decided_by.email
    else:
        decided_by_label = ""
    return ClaimRow(
        person_name=person.public_name,
        last_name=person.last_name,
        person_url=person_url,
        status=str(claim.get_status_display()),
        created_at=claim.created_at,
        decided_at=claim.decided_at,
        decided_by=decided_by_label,
        reason=claim.reason,
    )


def _report_row(report, target, moderator) -> ReportRow:
    title, url, note = _object_fields(target, moderator)
    return ReportRow(
        reason=str(report.get_reason_display()),
        status=str(report.get_status_display()),
        target_title=title,
        target_url=url,
        target_note=note,
        created_at=report.created_at,
    )


def _catalog_status(obj) -> str:
    if obj.merged_into_id:
        return str(_("Слито"))
    if obj.is_deleted:
        return str(_("Удалено"))
    return str(obj.get_status_display())


def _catalog_row(obj, moderator) -> tuple[str, str, str, datetime]:
    if obj.is_deleted or obj.merged_into_id:
        url = ""
    elif obj.is_published:
        url = obj.get_absolute_url()
    elif moderator.can_moderate(obj):
        url = _edit_url(obj)
    else:
        url = ""
    return obj.name, _catalog_status(obj), url, obj.created_at


def account_card(user, moderator) -> AccountCard:
    """Собрать страницу аккаунта: сводка и последние списки.

    Списки ограничены `LIST_LIMIT` и грузятся пачкой: число запросов
    не растёт с числом заявок, фото и комментариев пользователя.
    """
    summary = user_summary(user, moderator)

    claims = tuple(
        _claim_row(claim)
        for claim in user.person_claims.select_related("person", "decided_by").order_by(
            "-created_at", "-pk"
        )[:LIST_LIMIT]
    )
    photos = tuple(
        _photo_row(photo, moderator)
        for photo in _visible_photos_qs(user, moderator).order_by("-created_at", "-pk")[
            :LIST_LIMIT
        ]
    )

    comment_list = list(
        _CommentModel()
        .objects.filter(author=user)
        .select_related("content_type")
        .order_by("-created_at", "-pk")[:LIST_LIMIT]
    )
    comment_targets = targets_for(comment_list)
    comments = tuple(
        _comment_row(
            comment,
            comment_targets.get((comment.content_type_id, comment.object_id)),
            moderator,
        )
        for comment in comment_list
    )

    report_list = list(
        user.reports.select_related("content_type").order_by("-created_at", "-pk")[
            :LIST_LIMIT
        ]
    )
    report_targets = targets_for(report_list)
    reports = tuple(
        _report_row(
            report,
            report_targets.get((report.content_type_id, report.object_id)),
            moderator,
        )
        for report in report_list
    )

    teams = tuple(
        TeamRow(*_catalog_row(team, moderator))
        for team in _TeamModel()
        .objects.filter(created_by=user)
        .order_by("-created_at", "-pk")[:LIST_LIMIT]
    )
    events = tuple(
        EventRow(*_catalog_row(event, moderator))
        for event in _EventModel()
        .objects.filter(created_by=user)
        .order_by("-created_at", "-pk")[:LIST_LIMIT]
    )

    return AccountCard(
        summary=summary,
        claims=claims,
        photos=photos,
        comments=comments,
        reports=reports,
        teams=teams,
        events=events,
    )


def can_change_trust(actor, target) -> bool:
    """Может ли `actor` сменить статус доверенного автора у `target`.

    Модератор и суперадмин меняют доверие другому, но не себе: правило
    одно для всех, иначе модератор выдал бы себе автопубликацию своих
    объектов без второго человека. Анонимизированный аккаунт не трогаем.
    """
    if actor is None or not getattr(actor, "is_authenticated", False):
        return False
    if not actor.is_moderator:
        return False
    if target is None or actor.pk == target.pk:
        return False
    return not target.is_anonymized


def set_trusted(target, actor, trusted: bool) -> bool:
    """Выдать или снять доверие; `False`, если значение уже такое.

    Право проверяется здесь же: представление, шаблон и админка не должны
    заводить свои копии правила «не себе». Журнал пишется в той же
    транзакции, что и флаг, — иначе в базе остался бы статус без следа
    о том, кто его выдал.
    """
    if not can_change_trust(actor, target):
        raise PermissionDenied
    trusted = bool(trusted)
    if bool(target.is_trusted) == trusted:
        return False
    with transaction.atomic():
        target.is_trusted = trusted
        target.save(update_fields=["is_trusted"])
        message = (
            _("выдан статус доверенного автора")
            if trusted
            else _("снят статус доверенного автора")
        )
        LogEntry.objects.log_actions(
            user_id=actor.pk,
            queryset=[target],
            action_flag=CHANGE,
            change_message=str(message),
            single_object=True,
        )
    return True
