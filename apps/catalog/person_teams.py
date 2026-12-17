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

from dataclasses import dataclass, field

from django.db import IntegrityError
from django.db.models import Prefetch, Q
from django.utils.translation import gettext_lazy as _

from apps.catalog.models import Role, Team, TeamMembership
from apps.catalog.person_rules import can_contribute_person, can_edit_person
from apps.core.models import Status
from apps.core.shortcuts import visible_photos
from apps.photos.models import PhotoPerson, PhotoPersonRole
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


@dataclass(frozen=True)
class PhotoTeamYears:
    """Команда на снимках человека: годы и роли по подписям архива.

    Это не членство, а то, что видно на опубликованных фотографиях: блок
    «По снимкам архива» показывает факт, а подтверждённое членство человек
    добавляет сам, и тогда команда попадает в состав по годам.
    """

    team: Team
    years: tuple = field(default_factory=tuple)
    roles: tuple = field(default_factory=tuple)

    @property
    def years_label(self) -> str:
        """Годы одной строкой: «2010», «2010 — 2015», «год не указан»."""
        if not self.years:
            return str(_("год не указан"))
        if len(self.years) == 1:
            return str(self.years[0])
        return f"{self.years[0]} — {self.years[-1]}"

    @property
    def roles_label(self) -> str:
        """Роли без «игрока»: он на снимках человека обычен и шумит."""
        if not self.roles or set(self.roles) == {PhotoPersonRole.PLAYER}:
            return ""
        labels = dict(PhotoPersonRole.choices)
        return ", ".join(str(labels.get(role, role)) for role in self.roles)


def photo_team_years(person):
    """Команды, годы и роли, которые подтверждают снимки человека.

    Собирается из публичной выдачи и печатается на странице человека:
    снимок уже рассказывает «СКВ, 2010», и человеку не нужно вводить это
    заново, чтобы увидеть факт в карточке. В `bio` это не пишется:
    свободный текст принадлежит человеку, а производное пересчитывается
    после каждого нового фото — иначе оно разошлось бы с данными.

    Команда, которая уже есть в членствах, не повторяется: её показывает
    блок «Команды и роли», а здесь остаётся то, что ещё не подтвердили.
    """
    confirmed_ids = set(person.memberships.values_list("team_id", flat=True))
    photos = (
        visible_photos()
        .filter(photo_persons__person=person)
        .select_related("team")
        .prefetch_related(
            "extra_teams",
            Prefetch(
                "photo_persons",
                queryset=PhotoPerson.objects.filter(person=person),
            ),
        )
    )
    collected = {}
    for photo in photos:
        teams = []
        if photo.team_id:
            teams.append(photo.team)
        teams.extend(link.team for link in photo.extra_teams.all())
        roles = {link.role for link in photo.photo_persons.all()}
        for team in teams:
            if team.pk in confirmed_ids:
                continue
            entry = collected.setdefault(
                team.pk, {"team": team, "years": set(), "roles": set()}
            )
            if photo.year:
                entry["years"].add(photo.year)
            entry["roles"].update(roles)

    order = {PhotoPersonRole.PLAYER: 0, PhotoPersonRole.COACH: 1}
    return [
        PhotoTeamYears(
            team=entry["team"],
            years=tuple(sorted(entry["years"])),
            roles=tuple(
                sorted(entry["roles"], key=lambda role: (order.get(role, 9), role))
            ),
        )
        for entry in sorted(collected.values(), key=lambda item: item["team"].name)
    ]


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


def membership_team_queryset(user, person=None, photo=None):
    """Команды, которые принимает блок «Команды и роли».

    Резолв обязан смотреть на то же множество, что и подсказка `<datalist>`:
    команда, которую подсказка предложила, должна находиться при сохранении.
    Подсказка берёт команды со снимков человека (`person_photo_teams`),
    и черновик, который есть на фото, в неё попадает — а `team_queryset`
    его не видел. Человек выбирал «Москвич (Москва)» из списка и получал
    «Не удалось найти».

    Снимок подтверждает команду независимо от статуса публикации: фото
    человека уже опубликовано, и членство на черновик команды законно.
    """
    visible = team_queryset(user)
    if person is None:
        return visible
    confirmed = person_photo_teams(person, photo)
    return Team.objects.filter(
        Q(pk__in=visible.values("pk")) | Q(pk__in=confirmed.values("pk")),
        deleted_at__isnull=True,
    )


def resolve_team(user, value, person=None, photo=None):
    """Найти команду по названию тем же правилом, что форма загрузки фото.

    `person` и `photo` расширяют выборку командами со снимков человека:
    без них подсказка и резолв расходятся на чужом черновике.
    """
    return resolve_by_name(
        Team,
        value,
        membership_team_queryset(user, person, photo),
        lambda team: team.full_name,
    )
