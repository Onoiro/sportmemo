"""Правила публичного списка людей: выборка, отбор и порядок.

При `first_name_only` порядок идёт по первой букве фамилии и имени:
полная фамилия скрыта, но её первая буква и так стоит в публичном
имени, а сортировка по `last_name` раскрыла бы скрытую фамилию позицией
в списке. Правило живёт здесь, а не в шаблоне и не в представлении.
"""

from django.db.models import (
    Case,
    CharField,
    Count,
    Exists,
    F,
    IntegerField,
    OuterRef,
    Q,
    Subquery,
    Value,
    When,
)
from django.db.models.functions import Concat, Substr
from django.utils.translation import gettext_lazy as _

from apps.catalog.models import NameVisibility
from apps.catalog.roster import membership_years, team_fallback_years
from apps.core.models import Status
from apps.core.shortcuts import PHOTO_ORDERING, visible_people

PERSON_PAGE_SIZE = 24

PERSON_SORT_CHOICES = [
    ("surname_asc", _("Фамилия: А → Я")),
    ("surname_desc", _("Фамилия: Я → А")),
    ("birth_asc", _("Сначала старшие")),
    ("birth_desc", _("Сначала младшие")),
    ("photos_desc", _("Больше фото")),
    ("photos_asc", _("Меньше фото")),
    ("recent", _("Недавно добавленные")),
]
DEFAULT_PERSON_SORT = "surname_asc"
# Старые значения из ссылок и закладок: ведут к новому варианту.
PERSON_SORT_ALIASES = {
    "name": "surname_asc",
    "photos": "photos_desc",
}
PERSON_SORT_ORDER = {
    "surname_asc": ("_hidden", "_sort_name", "pk"),
    "surname_desc": ("_hidden", "-_sort_name", "pk"),
    "birth_asc": (
        "_hidden",
        F("birth_year").asc(nulls_last=True),
        "_sort_name",
        "pk",
    ),
    "birth_desc": (
        "_hidden",
        F("birth_year").desc(nulls_last=True),
        "_sort_name",
        "pk",
    ),
    "photos_desc": ("_hidden", "-photos_total", "_sort_name", "pk"),
    "photos_asc": ("_hidden", "photos_total", "_sort_name", "pk"),
    "recent": ("_hidden", "-created_at", "-pk"),
}


def normalize_person_sort(value):
    """Вариант сортировки из адреса: алиасы и мусор.

    Неизвестное значение считается вариантом по умолчанию: опечатка
    в ссылке не должна давать ошибку или странный порядок.
    """
    value = (value or "").strip()
    value = PERSON_SORT_ALIASES.get(value, value)
    if value in PERSON_SORT_ORDER:
        return value
    return DEFAULT_PERSON_SORT


def public_people():
    """Опубликованные люди с аннотациями для сортировки и карточки.

    Скрытые имена уходят в конец списка и не сравниваются по тексту:
    у них нет публичного имени, и сортировка по внутреннему значению
    снова выдала бы скрытые данные. `photos_total` аннотируется всегда:
    по нему сортирует список и его показывает карточка, а вторая аннотация
    в представлении дала бы другой ответ на той же странице.
    """
    return (
        visible_people()
        .annotate(
            _hidden=Case(
                When(name_visibility=NameVisibility.HIDDEN, then=Value(1)),
                default=Value(0),
                output_field=IntegerField(),
            ),
            _sort_name=Case(
                When(
                    name_visibility=NameVisibility.FULL,
                    then=Concat("last_name", Value(" "), "first_name"),
                ),
                When(
                    name_visibility=NameVisibility.FIRST_NAME_ONLY,
                    last_name="",
                    then=F("first_name"),
                ),
                When(
                    name_visibility=NameVisibility.FIRST_NAME_ONLY,
                    then=Concat(
                        Substr("last_name", 1, 1),
                        Value(" "),
                        "first_name",
                    ),
                ),
                default=Value(""),
                output_field=CharField(),
            ),
            photos_total=person_photos_count(),
        )
        .order_by(*PERSON_SORT_ORDER[DEFAULT_PERSON_SORT])
    )


def person_photos_count():
    """Число видимых фото с отметкой человека.

    Черновики, скрытые и удалённые не считаются: сортировка по ним
    выдала бы число, которого человек не видит на странице.
    """
    return Count(
        "photo_persons",
        filter=Q(
            photo_persons__photo__status=Status.PUBLISHED,
            photo_persons__photo__deleted_at__isnull=True,
        ),
        distinct=True,
    )


def _visible_photo_person():
    # Импорт внутри функции: `photos` зависит от `catalog`, и импорт
    # на уровне модуля дал бы цикл при загрузке приложений.
    from apps.photos.models import PhotoPerson

    return PhotoPerson.objects.filter(
        person=OuterRef("pk"),
        photo__status=Status.PUBLISHED,
        photo__deleted_at__isnull=True,
    )


def filter_by_team(queryset, team_id):
    """Люди, связанные с командой: членство или отметка на фото команды.

    Только членства потеряли бы людей, отмеченных на снимках команды без
    записи в составе. Отметка относится к команде снимка по эффективной
    команде: явная команда отметки, иначе основная команда снимка.
    Дополнительная команда сама по себе человека не притягивает — он
    играл не за неё. Отбор идёт через `Exists`, а не join: иначе человек
    с членством и отметкой на фото дал бы две строки.
    """
    from apps.catalog.models import TeamMembership

    membership = TeamMembership.objects.filter(person=OuterRef("pk"), team_id=team_id)
    link_team = _visible_photo_person().filter(team_id=team_id)
    main_team = _visible_photo_person().filter(
        team__isnull=True, photo__team_id=team_id
    )
    return queryset.filter(Exists(membership) | Exists(link_team) | Exists(main_team))


def filter_by_event(queryset, event_id):
    """Люди, отмеченные на видимом фото события.

    Связь `EventTeam` не берём: человек мог играть в команде в другой год,
    и фильтр показал бы всех её людей, а не участников турнира.
    """
    photos = _visible_photo_person().filter(photo__event_id=event_id)
    return queryset.filter(Exists(photos))


def person_years_map():
    """Годы каждого видимого человека: `dict person_id → set[int]`.

    Годы членств считает `membership_years()` из `roster.py`, годы фото —
    `Photo.year` видимых снимков с отметкой. Одно правило периодов на
    состав команды и фильтр.
    """
    from apps.catalog.models import TeamMembership
    from apps.photos.models import PhotoPerson

    people = visible_people()
    memberships = TeamMembership.objects.filter(person__in=people).values_list(
        "person_id", "team_id", "year_from", "year_to"
    )
    membership_rows = list(memberships)
    fallback_years = team_fallback_years(
        {team_id for _, team_id, _, _ in membership_rows}
    )
    result = {}
    for person_id, team_id, year_from, year_to in membership_rows:
        membership = TeamMembership(
            person_id=person_id,
            team_id=team_id,
            year_from=year_from,
            year_to=year_to,
        )
        result.setdefault(person_id, set()).update(
            membership_years(membership, fallback_years.get(team_id))
        )
    photo_years = (
        PhotoPerson.objects.filter(
            person__in=people,
            photo__status=Status.PUBLISHED,
            photo__deleted_at__isnull=True,
            photo__year__isnull=False,
        )
        .values_list("person_id", "photo__year")
        .distinct()
    )
    for person_id, year in photo_years:
        result.setdefault(person_id, set()).add(year)
    return result


def person_years():
    """Все годы, известные по видимым людям, от новых к старым."""
    years = set()
    for person_years_set in person_years_map().values():
        years.update(person_years_set)
    return sorted(years, reverse=True)


def filter_by_year(queryset, year):
    """Люди, у которых есть этот год: членство или видимое фото."""
    ids = [
        person_id for person_id, years in person_years_map().items() if year in years
    ]
    return queryset.filter(pk__in=ids)


def card_images(people):
    """URL картинки карточки: превью аватара или первое видимое фото.

    Собирается пачкой, чтобы число запросов не росло с порцией списка:
    `people` должны прийти с предвыбранным `avatar`. Правило картинки
    повторяет страницу человека — превью при видимом аватаре, иначе
    одиночный снимок, иначе первое видимое фото.
    """
    from apps.photos.models import Photo, PhotoPerson

    people = list(people)
    images = {}
    for person in people:
        if person.avatar_id and person.avatar.is_public and person.avatar_preview:
            images[person.pk] = person.avatar_preview.url
    pending = [person.pk for person in people if person.pk not in images]
    if not pending:
        return images

    order = tuple(
        f"-photo__{field[1:]}" if field.startswith("-") else f"photo__{field}"
        for field in PHOTO_ORDERING
    )
    # Число отметок считаем подзапросом: join по `photo` сузил бы выборку
    # до одного человека, и любое фото выглядело бы одиночным.
    people_count = (
        PhotoPerson.objects.filter(photo=OuterRef("photo_id"))
        .values("photo_id")
        .annotate(n=Count("pk"))
        .values("n")
    )
    chosen = {}
    single_rows = (
        PhotoPerson.objects.filter(
            person_id__in=pending,
            photo__status=Status.PUBLISHED,
            photo__deleted_at__isnull=True,
        )
        .annotate(people_count=Subquery(people_count))
        .filter(people_count=1)
        .order_by(*order)
        .values_list("person_id", "photo_id")
    )
    for person_id, photo_id in single_rows:
        chosen.setdefault(person_id, photo_id)
    remaining = [person_id for person_id in pending if person_id not in chosen]
    if remaining:
        rows = (
            PhotoPerson.objects.filter(
                person_id__in=remaining,
                photo__status=Status.PUBLISHED,
                photo__deleted_at__isnull=True,
            )
            .order_by(*order)
            .values_list("person_id", "photo_id")
        )
        for person_id, photo_id in rows:
            chosen.setdefault(person_id, photo_id)
    photos = Photo.objects.in_bulk(set(chosen.values()))
    for person_id, photo_id in chosen.items():
        photo = photos.get(photo_id)
        if photo is not None:
            images[person_id] = photo.thumbnail.url
    return images
