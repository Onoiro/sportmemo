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

from apps.catalog import positions as position_rules
from apps.catalog.models import Role, Team, TeamMembership
from apps.catalog.person_rules import can_contribute_person, can_edit_person
from apps.catalog.positions import normalize_positions, positions_label
from apps.core.models import Status
from apps.core.shortcuts import visible_photos
from apps.photos.models import PhotoPerson, PhotoPersonRole
from apps.photos.services import resolve_by_name

# Бейсбольная карьера — это несколько команд за двадцать лет, а не
# пятьдесят. Предел защищает блок от мусора и случайного двойного клика.
MAX_PERSON_MEMBERSHIPS = 20

# Реэкспорт: список амплуа и пометка «другое» раньше жили здесь, и
# существующие импорты должны продолжать работать.
POSITION_CHOICES = position_rules.POSITION_CHOICES
POSITION_OTHER = position_rules.POSITION_OTHER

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


def person_photo_teams(person, photo=None):
    """Команды, которые подтверждают снимки с человеком.

    Подсказка формы и право добавления берут один список: если подсказка
    предложит команду, которую правило потом не примет, человек увидит
    отказ после отправки. Снимок подтверждает только эффективную команду
    отметки (`PhotoPerson.effective_team`), а не все команды снимка:
    человек из дополнительной команды не подтверждает основную и наоборот.

    Роль важна: судья, зритель и фотограф команду не подтверждают — они
    не играли за неё. В список попадают только игрок и тренер.

    `photo` добавляет эффективную команду отметки на снимке, открытом
    прямо сейчас. Черновой и чужой снимок не участвует: он не виден
    постороннему, и подтверждать им нечего.
    """
    links = PhotoPerson.objects.filter(
        person=person,
        role__in=PHOTO_ROLE_TO_MEMBERSHIP_ROLE,
        photo__in=visible_photos(),
    )
    ids = set(links.exclude(team__isnull=True).values_list("team_id", flat=True))
    ids |= set(
        links.filter(team__isnull=True)
        .exclude(photo__team__isnull=True)
        .values_list("photo__team_id", flat=True)
    )
    if photo is not None and photo.is_public:
        link = photo.photo_persons.filter(
            person=person, role__in=PHOTO_ROLE_TO_MEMBERSHIP_ROLE
        ).first()
        if link is not None and link.effective_team_id:
            ids.add(link.effective_team_id)
    return Team.objects.filter(pk__in=ids, deleted_at__isnull=True).order_by("name")


def years_summary(years) -> str:
    """Годы одной строкой: подряд идущие — диапазоном, с разрывом — списком.

    «2009, 2010, 2015» превращается в «2009 — 2010, 2015». Правило одно
    для годов со снимков и для проверки склейки, поэтому живёт здесь,
    а не в шаблоне.
    """
    values = sorted({year for year in years if year is not None})
    if not values:
        return str(_("год не указан"))
    segments = []
    start = prev = values[0]
    for year in values[1:]:
        if year == prev + 1:
            prev = year
            continue
        segments.append((start, prev))
        start = prev = year
    segments.append((start, prev))
    parts = []
    for start, end in segments:
        parts.append(str(start) if start == end else f"{start} — {end}")
    return ", ".join(parts)


def _role_sort_key(role):
    order = {PhotoPersonRole.PLAYER: 0, PhotoPersonRole.COACH: 1}
    return (order.get(role, 9), role)


def roles_summary(roles) -> str:
    """Роли без «игрока»: он на снимках человека обычен и шумит."""
    if not roles or set(roles) == {PhotoPersonRole.PLAYER}:
        return ""
    labels = dict(PhotoPersonRole.choices)
    return ", ".join(
        str(labels.get(role, role)) for role in sorted(roles, key=_role_sort_key)
    )


@dataclass(frozen=True)
class CareerMembership:
    """Строка карьеры: членства с одними ролью, позицией и номером.

    Человек вносит членства по годам, и две записи одной команды с той же
    ролью и позицией различались только годом. На странице они читаются
    одной строкой: «игрок · 2009 — 2010 · pitcher».
    """

    role_label: str
    years_label: str
    position: str = ""
    number: str = ""


@dataclass(frozen=True)
class PhotoCareerFact:
    """Команда со снимков, которой ещё нет в подтверждённых членствах."""

    team: Team
    years_label: str = ""
    roles_label: str = ""


def _merged_years_label(memberships):
    """Годы группы членств одной строкой.

    Одиночное членство отдаёт свою подпись как есть: «с 2009» и «до 1998»
    не превращаются в «в 2009». Несколько одиночных лет (`year_from ==
    year_to`) склеиваются диапазоном; если среди них есть диапазон или
    открытый период, подписи перечисляются через запятую — иначе смысл
    периода терялся бы.
    """
    if len(memberships) == 1:
        return memberships[0].years_label
    years = set()
    for membership in memberships:
        if (
            membership.year_from
            and membership.year_to is not None
            and membership.year_from == membership.year_to
        ):
            years.add(membership.year_from)
        else:
            # Членства приходят от свежих к старым (порядок модели),
            # а человеку периоды читаются от ранних к поздним.
            ordered = sorted(memberships, key=_membership_start_key)
            return ", ".join(str(item.years_label) for item in ordered)
    return years_summary(years)


def _membership_start_key(membership):
    """Ключ хронологии: «до 1998», затем «с 2009», затем диапазоны."""
    return (
        membership.year_from is None,
        membership.year_from or 0,
        membership.year_to is None,
        membership.year_to or 0,
    )


def _membership_rows(memberships):
    """Сгруппировать членства команды в строки карьеры.

    Порядок групп — по первому появлению: членства уже отсортированы
    представлением от свежих к старым. Ключ группы берёт позицию через
    `positions_label()`: старые строки с другим порядком или написанием
    склеиваются в одну, а не дублируются на странице.
    """
    groups = {}
    order = []
    for membership in memberships:
        position = positions_label(membership.position)
        key = (membership.role, position, membership.number)
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(membership)
    return tuple(
        CareerMembership(
            role_label=str(groups[key][0].get_role_display()),
            years_label=_merged_years_label(groups[key]),
            position=key[1],
            number=groups[key][0].number,
        )
        for key in order
    )


def person_positions(memberships) -> list[str]:
    """Уникальные позиции всех членств для шапки карточки.

    Читаются через `normalize_positions()`: известные амплуа идут
    в порядке списка, незнакомые — в конце, дубли убираются. Шаблон
    получает готовый список и ничего не разбирает сам.
    """
    values = []
    for membership in memberships:
        values.extend(normalize_positions(membership.position))
    return normalize_positions(values)


@dataclass(frozen=True)
class CareerEntry:
    """Одна команда в блоке «Карьера»: членства и факты со снимков.

    Членство и снимки описывают одну и ту же команду и показываются
    в одной строке, а не двумя блоками. Годы снимков, которые уже входят
    в диапазон членства, не повторяются; год вне диапазона остаётся
    отдельной подписью и не растягивает членство.
    """

    team: Team
    memberships: tuple = field(default_factory=tuple)
    photo_years: tuple = field(default_factory=tuple)
    photo_roles: tuple = field(default_factory=tuple)

    @property
    def membership_rows(self):
        """Членства команды, сгруппированные по роли, позиции и номеру."""
        return _membership_rows(self.memberships)

    @property
    def photo_years_label(self) -> str:
        """Годы со снимков вне диапазона членства."""
        if not self.photo_years:
            return ""
        return years_summary(self.photo_years)

    @property
    def photo_roles_label(self) -> str:
        """Роли со снимков, которых нет в членствах."""
        return roles_summary(self.photo_roles)

    @property
    def has_photo_facts(self) -> bool:
        return bool(self.photo_years_label or self.photo_roles_label)


def _photo_team_data(person):
    """Команды, годы и роли со всех опубликованных снимков человека.

    Каждая отметка даёт одну запись по эффективной команде: пустая команда
    отметки значит основную команду снимка, явная — выбранную. Снимок
    с двумя командами больше не раздаёт обе каждому отмеченному.

    Роль вне `PHOTO_ROLE_TO_MEMBERSHIP_ROLE` пропускается: судья и зритель
    команду в «Карьеру» не дают.
    """
    photos = (
        visible_photos()
        .filter(photo_persons__person=person)
        .select_related("team")
        .prefetch_related(
            Prefetch(
                "photo_persons",
                queryset=PhotoPerson.objects.filter(person=person).select_related(
                    "team"
                ),
            ),
        )
    )
    collected = {}
    for photo in photos:
        for link in photo.photo_persons.all():
            if link.role not in PHOTO_ROLE_TO_MEMBERSHIP_ROLE:
                continue
            team = link.effective_team
            if team is None:
                continue
            entry = collected.setdefault(
                team.pk, {"team": team, "years": set(), "roles": set()}
            )
            if photo.year:
                entry["years"].add(photo.year)
            entry["roles"].add(link.role)
    return collected


def _year_covered_by_memberships(year, memberships) -> bool:
    """Входит ли год в диапазон хотя бы одного членства команды.

    Открытый диапазон («с 2009», «до 1998») считается покрывающим
    соответствующие годы: членство уже утверждает этот период. Членство
    без годов не покрывает ничего, и годы снимков остаются отдельно.
    """
    for membership in memberships:
        if membership.year_from and membership.year_to:
            if membership.year_from <= year <= membership.year_to:
                return True
        elif membership.year_from:
            if year >= membership.year_from:
                return True
        elif membership.year_to:
            if year <= membership.year_to:
                return True
    return False


def career_entries(person):
    """Карьера человека: членства и снимки по одной строке на команду.

    Снимок уже рассказывает «СКВ, 2010», и человеку не нужно вводить это
    заново. В `bio` это не пишется: свободный текст принадлежит человеку,
    а производное пересчитывается после каждого нового фото.

    Команда из членства не теряет факты со снимков: годы вне диапазона
    членства и роли, которых нет в членствах, дописываются к той же строке.
    Дублей нет: команда встречается один раз, а годы внутри диапазона
    членства не печатаются второй раз.
    """
    memberships = list(person.memberships.all())
    by_team = {}
    for membership in memberships:
        group = by_team.setdefault(
            membership.team_id,
            {"team": membership.team, "memberships": []},
        )
        group["memberships"].append(membership)

    photo_data = _photo_team_data(person)
    team_ids = set(by_team) | set(photo_data)
    entries = []
    for team_id in team_ids:
        group = by_team.get(team_id)
        facts = photo_data.get(team_id, {"years": set(), "roles": set()})
        team = group["team"] if group else facts["team"]
        team_memberships = tuple(group["memberships"]) if group else ()
        extra_years = tuple(
            sorted(
                year
                for year in facts["years"]
                if not _year_covered_by_memberships(year, team_memberships)
            )
        )
        membership_roles = {membership.role for membership in team_memberships}
        extra_roles = tuple(
            sorted(
                (role for role in facts["roles"] if role not in membership_roles),
                key=_role_sort_key,
            )
        )
        entries.append(
            CareerEntry(
                team=team,
                memberships=team_memberships,
                photo_years=extra_years,
                photo_roles=extra_roles,
            )
        )
    entries.sort(key=lambda entry: entry.team.name)
    return entries


def photo_career_facts(person):
    """Команды и годы со снимков, которых нет в подтверждённых членствах.

    Форма правки показывает их подсказкой: публичная «Карьера» берёт факты
    со снимков, и человек должен видеть, откуда взялась строка «по снимкам».
    """
    facts = []
    for entry in career_entries(person):
        if not entry.has_photo_facts:
            continue
        facts.append(
            PhotoCareerFact(
                team=entry.team,
                years_label=entry.photo_years_label,
                roles_label=entry.photo_roles_label,
            )
        )
    return facts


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
    Автор карточки, модератор, владелец и доверенный на опубликованном —
    через `can_edit_person`.
    """
    if user is None or not user.is_authenticated:
        return False
    if can_edit_person(user, person):
        return True
    return membership.created_by_id == user.pk


def membership_limit_reached(person) -> bool:
    """Исчерпан ли предел команд в карточке.

    Считаются членства, а не команды: человек мог быть в одной команде
    дважды с разными ролями, и это две строки.
    """
    return person.memberships.count() >= MAX_PERSON_MEMBERSHIPS


def add_membership(
    person,
    team,
    *,
    year_from=None,
    year_to=None,
    role=Role.PLAYER,
    position="",
    user=None,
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
            position=positions_label(position),
            created_by=author,
        )
    except IntegrityError:
        # Два одновременных клика: `UniqueConstraint` поймал второй,
        # и это не ошибка человека.
        return None


def update_membership(
    person, membership, *, team, year_from, year_to, role, position
) -> bool:
    """Изменить членство; `False` — чужая строка, дубль или сбой базы.

    Строка проверяется по человеку: номер угадывается по порядку, и
    чужое членство менять нельзя. `number` и `note` не входят в правку
    и остаются прежними — их ведёт админка. Дубль (та же команда, роль
    и год) не создаётся и не перезаписывает соседнюю строку.
    """
    if team is None or membership.person_id != person.pk:
        return False
    duplicate = (
        person.memberships.filter(team=team, role=role, year_from=year_from)
        .exclude(pk=membership.pk)
        .exists()
    )
    if duplicate:
        return False
    previous = (
        membership.team_id,
        membership.year_from,
        membership.year_to,
        membership.role,
        positions_label(membership.position),
    )
    membership.team = team
    membership.year_from = year_from
    membership.year_to = year_to
    membership.role = role
    membership.position = positions_label(position)
    try:
        membership.save()
    except IntegrityError:
        # Гонка двух правок: `UniqueConstraint` поймал вторую.
        (
            membership.team_id,
            membership.year_from,
            membership.year_to,
            membership.role,
            membership.position,
        ) = previous
        return False
    return True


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


def membership_team_options(user, person, photo=None):
    """Команды для подсказки и резолва в строке карьеры.

    Полный редактор видит команды с фото человека и обычную выборку
    (`team_queryset`), вкладчик — только команды с фото: другую ему
    всё равно не добавить, и подсказка не должна её обещать.
    """
    if can_edit_person(user, person):
        return membership_team_queryset(user, person, photo).order_by("name")
    return person_photo_teams(person, photo)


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
