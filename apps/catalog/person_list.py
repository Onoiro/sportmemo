"""Правила публичного списка людей: выборка и порядок.

Сортировка идёт по публичному имени, а не по фамилии: при
`first_name_only` порядок по `last_name` раскрыл бы скрытую фамилию
позицией в списке, даже если сама фамилия не выводится. Правило живёт
здесь, а не в шаблоне и не в представлении.
"""

from django.db.models import Case, CharField, F, IntegerField, Value, When
from django.db.models.functions import Concat

from apps.catalog.models import NameVisibility
from apps.core.shortcuts import visible_people

PERSON_PAGE_SIZE = 24


def public_people():
    """Опубликованные люди с аннотациями для алфавитного порядка.

    Скрытые имена уходят в конец списка и не сравниваются по тексту:
    у них нет публичного имени, и сортировка по внутреннему значению
    снова выдала бы скрытые данные. Внутри группы порядок стабильный —
    по `pk`.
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
                    then=F("first_name"),
                ),
                default=Value(""),
                output_field=CharField(),
            ),
        )
        .order_by("_hidden", "_sort_name", "pk")
    )
