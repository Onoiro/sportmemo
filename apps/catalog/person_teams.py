"""Команды и роли человека: членства в командах.

Членство (`TeamMembership`) — факт карточки, а не отметка на снимке:
на нём держится состав команды по годам и навигация «кто играл».
Правило добавления зависит от того, подтверждает ли команду снимок:
команду с фото добавляет любой вошедший, любую другую — только автор,
модератор или доверенный. Иначе чужому человеку приписали бы команду,
где он не играл.

Дедупликация живёт здесь, а не в `UniqueConstraint`: в PostgreSQL `NULL`
не равен `NULL`, и членства без года ограничение не держит. Вторая копия
правила в представлении разошлась бы с первой при первом изменении.
"""

from django.db import IntegrityError
from django.db.models import Q

from apps.catalog.models import Role, Team, TeamMembership
from apps.catalog.person_rules import can_contribute_person, can_edit_person
from apps.core.models import Status
from apps.core.shortcuts import visible_photos
from apps.photos.models import PhotoPersonRole
from apps.photos.services import resolve_by_name

# Бейсбольная карьера — это несколько команд за двадцать лет, а не
# пятьдесят. Предел защищает блок от мусора и случайного двойного клика.
MAX_PERSON_MEMBERSHIPS = 20

# В членство переходит только роль игрока и тренера: судья, зритель
# и фотограф не члены команды, и угадывать членство из отметки нельзя.
PHOTO_ROLE_TO_MEMBERSHIP_ROLE = {
    PhotoPersonRole.PLAYER: Role.PLAYER,
    PhotoPersonRole.COACH: Role.COACH,
}


def membership_role_from_photo_role(role):
    """Роль отметки на фото в роль команды, или `None`.

    Отметка «судья» не значит «играл за эту команду»: членство из неё
    не выводится, и молчаливое «игрок» было бы выдумкой.
    """
    return PHOTO_ROLE_TO_MEMBERSHIP_ROLE.get(role)


def photo_team_choices(photo) -> tuple:
    """Команды снимка: основная первой, затем дополнительные по названию."""
    if photo is None:
        return ()
    teams = []
    if photo.team_id:
        teams.append(photo.team)
    extra = photo.photo_teams.select_related("team").order_by("team__name")
    teams.extend(link.team for link in extra)
    return tuple(teams)


def person_photo_teams(person, photo=None):
    """Команды, которые подтверждают снимки с человеком.

    Подсказка формы и право добавления берут один список: если подсказка
    предложит команду, которую правило потом не примет, человек увидит
    отказ после отправки. Считаются обе связи — основная и дополнительные:
    снимок подтверждает любую команду, что на нём есть.

    `photo` добавляет команды снимка, открытого прямо сейчас. Черновой
    и чужой снимок не участвует: он не виден постороннему, и подтверждать
    им нечего.
    """
    photos = visible_photos().filter(photo_persons__person=person)
    ids = set(photos.exclude(team__isnull=True).values_list("team_id", flat=True))
    ids |= set(
        photos.exclude(extra_teams__isnull=True).values_list(
            "extra_teams__pk", flat=True
        )
    )
    if photo is not None and photo.is_public:
        if photo.photo_persons.filter(person=person).exists():
            ids |= {team.pk for team in photo_team_choices(photo)}
    return Team.objects.filter(pk__in=ids, deleted_at__isnull=True).order_by("name")


def can_add_membership(user, person, team, photo=None) -> bool:
    """Может ли пользователь добавить человека в команду.

    Команду, которая есть на снимке с человеком, добавляет любой вошедший:
    снимок её подтверждает. Любую другую — только автор, модератор или
    доверенный (`can_edit_person`): иначе чужому человеку приписали бы
    команду, где он не играл.
    """
    if user is None or not user.is_authenticated or team is None:
        return False
    if can_edit_person(user, person):
        return True
    if not can_contribute_person(user, person):
        return False
    return person_photo_teams(person, photo).filter(pk=team.pk).exists()


def can_remove_membership(user, person, membership) -> bool:
    """Может ли пользователь снять членство.

    Ошибочную команду исправляет тот, кто её добавил: он знал, что делал.
    Автор карточки, модератор и доверенный — как при правке, а доверенный
    только на опубликованном человеке, как и у отметки на фото.
    """
    if user is None or not user.is_authenticated:
        return False
    if can_edit_person(user, person):
        return True
    if membership.created_by_id == user.pk:
        return True
    return user.is_trusted and person.is_published


def membership_limit_reached(person) -> bool:
    """Исчерпан ли предел команд в карточке.

    Считаются членства, а не команды: человек мог быть в одной команде
    дважды с разными ролями, и это две строки.
    """
    return person.memberships.count() >= MAX_PERSON_MEMBERSHIPS


def add_membership(
    person, team, *, year_from=None, year_to=None, role=Role.PLAYER, user=None
):
    """Добавить членство; `None` — такое уже есть или предел исчерпан.

    Дедупликация сравнивает `year_from` в Python, а не только в SQL:
    `UniqueConstraint` членства без года не держит, и без проверки они
    размножались бы двойным кликом. Роль в сравнении участвует: человек
    мог быть в одной команде и игроком, и тренером.
    """
    if team is None:
        return None
    if membership_limit_reached(person):
        return None
    exists = person.memberships.filter(
        team=team, role=role, year_from=year_from
    ).exists()
    if exists:
        return None
    author = user if user is not None and user.is_authenticated else None
    try:
        return TeamMembership.objects.create(
            person=person,
            team=team,
            year_from=year_from,
            year_to=year_to,
            role=role,
            created_by=author,
        )
    except IntegrityError:
        # Два одновременных клика: `UniqueConstraint` поймал второй,
        # и это не ошибка человека.
        return None


def remove_membership(person, membership) -> bool:
    """Снять членство.

    Членство ищется вместе с человеком у вызывающего, здесь только защита
    от чужой строки: номер угадывается по порядку.
    """
    if membership.person_id != person.pk:
        return False
    membership.delete()
    return True


def team_queryset(user):
    """Что видно при резолве команды.

    Опубликованные команды и свои черновики: команду заводят прямо перед
    тем, как указать её человеку, и модератор ещё не успел её опубликовать.
    Вид спорта в выборке не участвует: человек не привязан к виду спорта
    (инвариант № 1), и команда из другого вида — законная.
    """
    visible = Q(status=Status.PUBLISHED)
    if user is not None and user.is_authenticated:
        visible |= Q(created_by=user)
    return Team.objects.filter(deleted_at__isnull=True).filter(visible)


def resolve_team(user, value):
    """Найти команду по названию тем же правилом, что форма загрузки фото."""
    return resolve_by_name(
        Team, value, team_queryset(user), lambda team: team.full_name
    )
