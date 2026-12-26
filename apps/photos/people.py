"""Кто может быть отмечен на фото и как его подписать.

Правило видимости одно на подсказку и на резолв: если подсказка
предложит человека, которого резолв потом не найдёт, автор увидит
в списке имя, а после отправки — «не нашли такого». Поэтому
`person_options()` и `resolve_person()` работают через одну выборку
`_visible_persons()`.

Приватность имени решается здесь, а не в шаблоне: скрытый человек
не показывается вовсе, а фамилия и варианты имён участвуют в поиске
только при полной видимости — триграммный индекс хранит «сырую»
фамилию, и поиск по ней раскрыл бы то, что `public_name` прячет.
`display_name` не ищется никогда.

Порядок кандидатов повторяет то, как человек вспоминает снимок: сначала
люди из состава команд фото за его год, потом остальные. Команд на снимке
бывает две и больше, и человек из второй так же вероятен, как из основной.
Логика периодов не дублируется, её даёт
`apps.catalog.roster.membership_years()`.
"""

from dataclasses import dataclass
from datetime import date

from django.db import IntegrityError, transaction
from django.db.models import Case, IntegerField, Q, Value, When

from apps.catalog.models import (
    NameKind,
    NameVisibility,
    Person,
    PersonName,
    TeamMembership,
)
from apps.catalog.roster import membership_years
from apps.core.models import Status
from apps.moderation.services import initial_status_for
from apps.photos.models import PhotoPerson
from apps.photos.services import can_edit_photo

# Сколько кандидатов показывать в подсказке и в поиске. Больше человек
# не прочитает с телефона, а запрос на строку подписи дорожает.
SEARCH_LIMIT = 20

# Предел людей на одном фото: защита от двойного клика и от мусора.
MAX_PHOTO_PEOPLE = 30

# Совершеннолетие по году рождения. Даты рождения нет, поэтому «исполнилось
# 18» доказуемо только с девятнадцати лет: родившийся в 2008 году в 2026-м
# может быть 17 или 18 лет, и фамилию такого человека публиковать нельзя.
ADULT_AGE = 18
ADULT_BIRTH_YEAR_MARGIN = 1


def is_adult_birth_year(birth_year, *, today=None) -> bool:
    """Доказывает ли год рождения совершеннолетие.

    Год — утверждение вкладчика, а не документ: он снимает с модератора
    рутину, но не заменяет решение. Пустой год и год моложе порога
    дают `False`: сомнение решается в пользу защиты несовершеннолетних
    (инвариант № 8). `today` подставляется тестами.
    """
    if birth_year is None:
        return False
    try:
        birth_year = int(birth_year)
    except (TypeError, ValueError):
        return False
    today = today or date.today()
    return birth_year <= today.year - ADULT_AGE - ADULT_BIRTH_YEAR_MARGIN


@dataclass(frozen=True)
class PersonOption:
    """Готовый кандидат: объект, подпись и признак состава команды."""

    person: Person
    label: str
    is_team_member: bool


@dataclass(frozen=True)
class PersonCreationPolicy:
    """Что получит новый человек: статус, видимость имени и право выбора.

    `name_visibility=None` значит «оставить выбор формы»: его получает
    только привилегированный. Вторая копия этого правила в форме разошлась
    бы с сервисом при первой же правке.
    """

    status: str
    name_visibility: str | None
    can_choose_visibility: bool


def person_creation_policy(user, photo, *, birth_year=None) -> PersonCreationPolicy:
    """Правило создания человека: на фото и без него.

    Привилегированный — автор, модератор области и доверенный: он выбирает
    видимость имени, а статус даёт `initial_status_for()`. Остальные
    вошедшие заводят черновик: фамилию несовершеннолетнего публикует
    модератор, а не случайный вкладчик (инвариант № 8).

    У вкладчика видимость решает год рождения: доказуемо совершеннолетний
    получает полное имя, остальные — только имя. Год приходит из формы,
    а сервис передаёт его из несохранённого человека; шаблон зовёт политику
    без года, потому что право выбора от года не зависит.

    Доверенный добавлен явно: он публикует своё сразу, но чужое фото
    не правит, поэтому `can_edit_photo()` его не покрывает.

    `photo=None` — человек заводится без снимка (список людей). Автора
    фото тогда нет, и привилегированный — доверенный или модератор:
    у человека нет вида спорта, и `can_moderate(None)` спрашивает роль
    без области (инвариант № 1).
    """
    authenticated = user is not None and user.is_authenticated
    if photo is None:
        privileged = authenticated and (user.is_trusted or user.can_moderate(None))
    else:
        privileged = authenticated and (can_edit_photo(user, photo) or user.is_trusted)
    if privileged:
        return PersonCreationPolicy(
            status=initial_status_for(user),
            name_visibility=None,
            can_choose_visibility=True,
        )
    visibility = (
        NameVisibility.FULL
        if is_adult_birth_year(birth_year)
        else NameVisibility.FIRST_NAME_ONLY
    )
    return PersonCreationPolicy(
        status=Status.DRAFT,
        name_visibility=visibility,
        can_choose_visibility=False,
    )


def _normalize(value) -> str:
    """Схлопнуть пробелы и привести к одному регистру для сравнения."""
    return " ".join(str(value or "").split()).casefold()


def _visible_persons(photo, user):
    """Люди, которых автор вправе увидеть в кандидатах.

    `Person.public` не отдаёт удалённых и слитых. Опубликованные видны
    всем, свои черновики — автору, уже отмеченные на этом фото — тоже
    (иначе снять отметку с чужого черновика было бы нечем). Скрытое имя
    исключено всегда: у такого человека нет публичной подписи.
    """
    visible = Q(status=Status.PUBLISHED) | Q(photo_persons__photo=photo)
    if user is not None and user.is_authenticated:
        visible |= Q(created_by=user)
    return Person.public.filter(visible).exclude(name_visibility=NameVisibility.HIDDEN)


def _match_q(text: str) -> Q:
    """Условие поиска по введённому тексту.

    Имя ищется всегда. Фамилия, отчество и варианты имён — только при
    полной видимости: у человека с `first_name_only` фамилия в базе есть,
    но публиковать её нельзя.
    """
    full = Q(name_visibility=NameVisibility.FULL)
    matched = Q(first_name__icontains=text)
    matched |= Q(last_name__icontains=text) & full
    matched |= Q(middle_name__icontains=text) & full
    matched |= Q(names__value__icontains=text) & full
    return matched


def _word_q(words) -> Q:
    """Сузить выборку до людей, у которых встречается хотя бы одно слово.

    Резолв всё равно сравнивает точные имена, а этот фильтр только
    избавляет от чтения всего архива ради нескольких совпадений.
    """
    narrowed = Q()
    for word in words:
        narrowed |= Q(first_name__iexact=word)
        narrowed |= Q(last_name__iexact=word)
        narrowed |= Q(middle_name__iexact=word)
        narrowed |= Q(names__value__icontains=word)
    return narrowed


def _photo_team_ids(photo) -> tuple:
    """id всех команд фото: основная первой, дополнительные по названию.

    На снимке почти всегда две команды, и человек из второй так же
    вероятен, как из основной. Поэтому подсказка и подпись смотрят
    на весь набор, а не только на `photo.team`.
    """
    return tuple(team.pk for team in photo.teams)


def _roster_ids(photo, team_ids) -> set[int]:
    """Люди из состава всех команд фото за его год.

    Год у фото не заполнен — весь состав: гадать, какой год имел
    в виду автор, нельзя. Незакрытые периоды считает `membership_years()`
    с годом фото как верхней границей. Один запрос на все команды:
    команд не больше четырёх, но лишние запросы на строку подсказки
    не нужны.
    """
    if not team_ids:
        return set()

    ids = set()
    for membership in TeamMembership.objects.filter(team_id__in=team_ids):
        if photo.year is None or photo.year in membership_years(membership, photo.year):
            ids.add(membership.person_id)
    return ids


def _ordered(queryset, roster_ids):
    """Сначала состав команды, затем обычный порядок по фамилии и имени."""
    order = []
    if roster_ids:
        order.append(
            Case(
                When(pk__in=roster_ids, then=Value(0)),
                default=Value(1),
                output_field=IntegerField(),
            )
        )
    return queryset.order_by(*order, "last_name", "first_name", "pk")


def _membership_team(person, team_ids):
    """Команда для подписи: из команд фото, иначе последняя по годам.

    Подпись «Иванов Сергей, 1971, Соколы» должна называть ту команду,
    которая стоит на снимке. Если человек играл в обеих, берётся более
    позднее членство: порядок `TeamMembership` уже идёт по убыванию года.
    """
    memberships = list(person.memberships.all())
    for membership in memberships:
        if membership.team_id in team_ids:
            return membership.team
    return memberships[0].team if memberships else None


def _membership_year(person):
    """Последний известный год членства — замена году рождения в подписи."""
    years = [
        year
        for membership in person.memberships.all()
        for year in (membership.year_to, membership.year_from)
        if year
    ]
    return max(years) if years else None


def _option(person, *, team_ids, roster_ids) -> PersonOption:
    """Собрать подпись один раз: шаблон печатает готовую строку.

    «Иванов Сергей» без контекста ничего не говорит, когда Ивановых
    в архиве пятеро, поэтому в подпись идут год и команда.
    """
    parts = [person.public_name]
    year = person.birth_year or _membership_year(person)
    if year:
        parts.append(str(year))
    team = _membership_team(person, team_ids)
    if team:
        parts.append(team.name)
    return PersonOption(
        person=person,
        label=", ".join(parts),
        is_team_member=person.pk in roster_ids,
    )


def _prepared(photo, user, *, text=""):
    """Общая выборка кандидатов: видимость, фильтр, порядок, предвыборка."""
    queryset = _visible_persons(photo, user)
    if text:
        queryset = queryset.filter(_match_q(text))
    team_ids = _photo_team_ids(photo)
    roster_ids = _roster_ids(photo, team_ids)
    queryset = _ordered(queryset.distinct(), roster_ids)
    # Подпись берёт команду и год из членств: без предвыборки это был бы
    # запрос на каждую строку списка.
    return (
        queryset.prefetch_related("memberships__team", "names"),
        roster_ids,
        team_ids,
    )


def person_options(photo, user, query="") -> list[PersonOption]:
    """Кандидаты для подсказки и поиска, лучшие первыми."""
    queryset, roster_ids, team_ids = _prepared(photo, user, text=_normalize(query))
    return [
        _option(person, team_ids=team_ids, roster_ids=roster_ids)
        for person in queryset[:SEARCH_LIMIT]
    ]


def _match_names(person) -> set[str]:
    """Все допустимые написания имени для точного сравнения."""
    names = {_normalize(person.public_name)}
    if not person.is_full_name_public:
        # У `first_name_only` и `hidden` фамилия не публикуется: сравнивать
        # с полным именем значило бы находить человека по скрытой фамилии.
        return names
    names.add(_normalize(person.full_name))
    names.add(_normalize(f"{person.last_name} {person.first_name}"))
    names.add(
        _normalize(f"{person.last_name} {person.first_name} {person.middle_name}")
    )
    names.update(_normalize(variant.value) for variant in person.names.all())
    return names


def resolve_person(photo, user, value) -> list[PersonOption]:
    """Кандидаты по введённому имени: 0 — не нашли, >1 — уточнить.

    Сравнение точное и с обратным порядком: «Иванов Сергей» и «Сергей
    Иванов» одинаково часты, а угадывание дало бы отметку не на того.
    """
    text = _normalize(value)
    if not text:
        return []

    words = text.split()
    queryset, roster_ids, team_ids = _prepared(photo, user, text="")
    queryset = queryset.filter(_word_q(words))
    matched = [person for person in queryset if text in _match_names(person)]
    return [
        _option(person, team_ids=team_ids, roster_ids=roster_ids)
        for person in matched[:SEARCH_LIMIT]
    ]


def people_limit_reached(photo) -> bool:
    """Исчерпан ли предел людей на одном фото."""
    return photo.photo_persons.count() >= MAX_PHOTO_PEOPLE


def has_draft_people(photo) -> bool:
    """Есть ли на фото люди, которые ждут проверки модератора.

    Подпись «черновик опубликует модератор» нужна только при `draft`:
    у отклонённого и скрытого причина другая, и обещать публикацию нельзя.
    Считается по уже предвыбранным связям, поэтому запросов не добавляет.
    """
    return any(link.person.status == Status.DRAFT for link in photo.photo_persons.all())


def normalize_person_team(photo, team):
    """Привести команду отметки к хранимому виду.

    Основная команда снимка всегда хранится как `NULL`: два способа
    записать одно и то же разошлись бы в фильтре и в сравнении.
    Явная команда обязана быть среди команд снимка, иначе отметка
    осталась бы с командой, которой на фото нет.
    """
    if team is None or team.pk == photo.team_id:
        return None
    if team.pk in {t.pk for t in photo.teams}:
        return team
    raise ValueError("Команда не указана на снимке")


def add_person(
    photo, person, *, user, role, position="", team=None
) -> PhotoPerson | None:
    """Отметить человека на фото. `None` — уже отмечен или предел.

    `get_or_create` держит двойной клик по «Добавить»: уникальность пары
    `(photo, person)` не даст второй связи, а автор увидит «уже отмечен»
    вместо страницы с ошибкой. `IntegrityError` при гонке двух запросов
    тоже означает «уже отмечен», поэтому наружу он не выходит.

    Команда нормализуется до записи: основная становится `NULL`,
    а чужая команда — `ValueError`, а не отметка с чужим названием.
    Существующая отметка команду не перетирает: `get_or_create` её не
    трогает.
    """
    team = normalize_person_team(photo, team)
    if people_limit_reached(photo):
        return None
    try:
        with transaction.atomic():
            link, created = PhotoPerson.objects.get_or_create(
                photo=photo,
                person=person,
                defaults={
                    "role": role,
                    "position": position,
                    "team": team,
                    "added_by": user,
                },
            )
    except IntegrityError:
        return None
    return link if created else None


def remove_person(photo, link) -> bool:
    """Снять отметку. `False` — связи уже нет или она с другого фото.

    Номер связи угадывается по порядку, поэтому принадлежность фото
    проверяется здесь, а не только правом на правку: иначе по чужому
    номеру можно было бы снять отметку с другого снимка.
    """
    if link.photo_id != photo.pk:
        return False
    deleted, _ = PhotoPerson.objects.filter(pk=link.pk, photo=photo).delete()
    return bool(deleted)


def _save_new_person(person, user, alias="", photo=None) -> Person:
    """Записать нового человека: политика, статус, видимость и вариант имени.

    Один путь для создания на фото и без него: статус и видимость имени
    берутся из политики, а не из формы. Обычный вкладчик не выбирает
    видимость, и `full` из подделанного POST не должен опубликовать
    фамилию (инвариант № 8).

    Введённое в поиске имя пишется в `PersonName`: «Алеша Петров» иначе
    не найдётся ни поиском, ни триграммами. Мусорный вариант (пустой или
    равный полному имени) не пишется — он мешал бы слиянию дубликатов.
    """
    alias = " ".join(str(alias or "").split())
    policy = person_creation_policy(user, photo, birth_year=person.birth_year)
    person.status = policy.status
    if policy.name_visibility is not None:
        person.name_visibility = policy.name_visibility
    person.created_by = user
    person.save()
    if alias and _normalize(alias) != _normalize(person.full_name):
        PersonName.objects.get_or_create(
            person=person,
            value=alias,
            defaults={"kind": NameKind.ALT_SPELLING},
        )
    return person


def create_person(person, *, user, alias="") -> Person:
    """Сохранить человека без фото одной транзакцией.

    Список людей — входная точка архива: завести человека теперь можно
    и без снимка. Правило то же, что на фото, только без отметки;
    привилегированный выбирает видимость, остальные получают черновик.
    """
    with transaction.atomic():
        return _save_new_person(person, user, alias)


def create_person_for_photo(
    photo, person, *, user, role, position="", alias="", team=None
) -> Person:
    """Сохранить человека, вариант имени и отметку одной транзакцией.

    Человек заводится из фото и почти всегда нужен на нём, поэтому
    отметка создаётся сразу. Ошибка на втором шаге откатила бы и человека,
    иначе в архиве остался бы сирота без единого снимка.

    Статус, видимость и вариант имени пишет общий `_save_new_person()`:
    правило одно на создание с фото и без него.
    """
    with transaction.atomic():
        # Предел проверяется до сохранения человека: заведённый без
        # отметки человек остался бы в архиве сиротой, а откатывать
        # успешное создание молча — терять ввод автора.
        if people_limit_reached(photo):
            raise ValueError("Предел людей на фото исчерпан")
        _save_new_person(person, user, alias, photo=photo)
        add_person(photo, person, user=user, role=role, position=position, team=team)
    return person
