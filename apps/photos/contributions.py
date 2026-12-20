"""Вклад сообщества в чужое фото: счётчики, лимиты и подписи.

Своей таблицы вклада нет: правки уже пишутся в `Photo.history`
(`django-simple-history`), а отметки людей — в `PhotoPerson`. Второй журнал
пришлось бы держать в согласии с первым, и он разошёлся бы на первом же
изменении формы. Поэтому счётчики читают существующие записи.

Правка своего фото — авторская работа, а не вклад: человек оцифровывает
альбом и заполняет десятки снимков подряд. Лимит считается только по чужим
фото, а автор, доверенный и модератор не ограничены вовсе.

Граница лимита мягкая: начатая правка сохраняется целиком, даже если
перешагнула порог, — дробить форму и терять ввод хуже, чем небольшой
перебор. Следующая правка блокируется.
"""

from dataclasses import dataclass
from datetime import timedelta

from django.utils import timezone

from apps.catalog.models import Person
from apps.core.authors import user_label
from apps.photos.models import Photo, PhotoPerson, PhotoTeam

DAILY_FIELD_LIMIT = 30
DAILY_PEOPLE_LIMIT = 20

# Поля, которые пишет форма дополнения. `title`, `taken_date` и `source`
# в ней отсутствуют: их правит автор в полной форме или модератор
# в админке, и вклад сообщества их не касается.
CONTRIBUTED_FIELDS = (
    "year",
    "team_id",
    "event_id",
    "caption",
    "source_origin",
    "source_note",
)


@dataclass(frozen=True)
class ContributionCount:
    """Сколько вклада человек внёс за скользящие сутки."""

    fields: int
    people: int
    # Дополнительные команды считаются полями: это тот же вклад в подпись,
    # и отдельный предел на команды человеку не объяснить.
    teams: int = 0


def _changed_fields(record, previous) -> int:
    """Сколько полей вклада изменила одна запись истории.

    Считаются поля, а не сохранения: форма с подписью и годом — это два
    поля, а не одна правка. Запись, где менялся только статус, даёт ноль
    и в подписи вкладчика не появляется.
    """
    return sum(
        1
        for name in CONTRIBUTED_FIELDS
        if getattr(record, name) != getattr(previous, name)
    )


def contributions_today(user) -> ContributionCount:
    """Вклад человека за последние 24 часа по чужим фото.

    Окно скользящее, а не календарное: «в сутки» для человека означает
    «за последние сутки». Свои фото не считаются — это авторская работа.
    Записи без `history_user` пропускаются: это служебные сохранения,
    а не вклад, и приписать их человеку нельзя.
    """
    if user is None or not user.is_authenticated:
        return ContributionCount(fields=0, people=0)

    since = timezone.now() - timedelta(hours=24)
    history = Photo.history.model
    window = list(
        history.objects.filter(
            history_user=user,
            history_type="~",
            history_date__gte=since,
        )
        .exclude(uploaded_by_id=user.pk)
        .order_by("id", "history_id")
    )
    window_ids = {record.history_id for record in window}
    fields = 0
    if window_ids:
        # Один запрос на историю затронутых фото: предыдущая запись нужна
        # для сравнения, и отдельный запрос на каждую правку повторял бы
        # выборку по одному и тому же фото.
        previous = {}
        for record in history.objects.filter(
            id__in={record.id for record in window}
        ).order_by("id", "history_id"):
            before = previous.get(record.id)
            if record.history_id in window_ids and before is not None:
                fields += _changed_fields(record, before)
            previous[record.id] = record

    people = (
        PhotoPerson.objects.filter(added_by=user, added_at__gte=since)
        .exclude(photo__uploaded_by=user)
        .count()
    )
    # Снятие команды лимит не расходует: считается только добавление,
    # а исправление чужой ошибки — не вклад в подпись.
    teams_count = (
        PhotoTeam.objects.filter(added_by=user, added_at__gte=since)
        .exclude(photo__uploaded_by=user)
        .count()
    )
    return ContributionCount(fields=fields, people=people, teams=teams_count)


def limits_apply(user, photo) -> bool:
    """Действует ли суточный лимит на этого человека у этого фото.

    Аноним ничего не дополняет, автор заполняет свой альбом, а доверенный
    автор и модератор отвечают за качество сами: ограничивать их значило
    бы мешать работе, которую они и так делают постоянно.
    """
    if user is None or not user.is_authenticated:
        return False
    if photo.uploaded_by_id == user.pk:
        return False
    return not (user.is_trusted or user.is_moderator)


def field_limit_reached(user, photo) -> bool:
    """Исчерпан ли суточный лимит изменённых полей.

    Дополнительная команда — тоже поле: она меняет подпись снимка так же,
    как год или событие. Предел общий, иначе человек обходил бы его,
    дописывая команды вместо полей.
    """
    if not limits_apply(user, photo):
        return False
    counted = contributions_today(user)
    return counted.fields + counted.teams >= DAILY_FIELD_LIMIT


def people_limit_reached(user, photo) -> bool:
    """Исчерпан ли суточный лимит добавленных людей."""
    if not limits_apply(user, photo):
        return False
    return contributions_today(user).people >= DAILY_PEOPLE_LIMIT


def created_people_today(user) -> int:
    """Сколько людей человек завёл за последние 24 часа.

    Считаются все карточки, включая удалённые и слитые: иначе лимит
    обходился бы удалением. Окно скользящее, как у вклада в чужие фото.
    """
    if user is None or not user.is_authenticated:
        return 0
    since = timezone.now() - timedelta(hours=24)
    return Person.objects.filter(created_by=user, created_at__gte=since).count()


def person_creation_limit_reached(user) -> bool:
    """Исчерпан ли суточный лимит создания людей без фото.

    Лимит только для обычного аккаунта: доверенный и модератор отвечают
    за качество сами. Предел тот же, что у отметок на фото, — иначе
    спам карточками шёл бы в обход отметок.
    """
    if user is None or not user.is_authenticated:
        return False
    if user.is_trusted or user.is_moderator:
        return False
    return created_people_today(user) >= DAILY_PEOPLE_LIMIT


def photo_contributors(photo) -> list[str]:
    """Кто дополнил сведения чужого фото, по алфавиту и без дублей.

    Вкладчик людей берётся из `PhotoPerson.added_by`, вкладчик команд —
    из `PhotoTeam.added_by`, вкладчик полей — из истории. Автор фото
    не входит: он заполнял свой снимок, а не дополнял чужой. Модератор,
    менявший только статус, тоже не входит — `_changed_fields` даёт ноль.
    Подпись строит `user_label()`, а не `User.__str__`: email на публичной
    странице был бы утечкой.
    """
    users = {}
    for link in photo.photo_persons.all():
        if link.added_by_id is None or link.added_by_id == photo.uploaded_by_id:
            continue
        users[link.added_by_id] = link.added_by

    # Вторую команду на снимке знает не только автор, и её вкладчик тоже
    # заслужил подпись: без этого блок называл бы не всех.
    for link in photo.photo_teams.all():
        if link.added_by_id is None or link.added_by_id == photo.uploaded_by_id:
            continue
        users[link.added_by_id] = link.added_by

    history = Photo.history.model
    previous = None
    for record in (
        history.objects.filter(id=photo.pk)
        .select_related("history_user")
        .order_by("history_id")
    ):
        if (
            previous is not None
            and record.history_type == "~"
            and record.history_user_id is not None
            and record.history_user_id != photo.uploaded_by_id
            and _changed_fields(record, previous)
        ):
            users[record.history_user_id] = record.history_user
        previous = record

    return sorted({user_label(user) for user in users.values()})
