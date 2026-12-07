"""Отбор неполных фото для страницы «Помогите опознать».

Правило «что считать неполным» живёт в `completeness.py`, а здесь только
выборка и фильтр по команде. Варианты фильтра и нормализованный запрос
для `canonical` собираются в этом модуле: шаблон печатает готовые подписи
и ничего не сравнивает с `request.GET`.

Справочник команд считается по всей выборке, а не по отфильтрованной:
иначе после выбора команды остальные варианты исчезли бы из списка,
и снять фильтр было бы нечем.
"""

from dataclasses import dataclass

from django.db.models import Q
from django.http import QueryDict

from apps.core.shortcuts import visible_photos, with_people_flag
from apps.photos.completeness import incomplete_q


@dataclass(frozen=True)
class TeamOption:
    """Вариант фильтра по команде."""

    value: str
    label: str
    selected: bool = False


@dataclass(frozen=True)
class IdentifyFilters:
    """Результат отбора: выборка, варианты команд и нормализованный запрос.

    `query` содержит только применённый фильтр: мусор в адресе не должен
    попадать в `canonical` и создавать «разные» адреса одной выдачи.
    """

    queryset: object
    options: tuple
    selected: str
    reset_url: str
    query: QueryDict


def identify_photos():
    """Опубликованные неполные фото.

    Аннотация `has_people` обязательна: без неё `incomplete_q()` поднимет
    `FieldError`. Это защита от тихо неверного отбора, а не лишний шаг.
    """
    return with_people_flag(visible_photos()).filter(incomplete_q())


def _team_pairs(queryset):
    """Пары «slug, название» команд, у которых есть неполные фото.

    Команда бывает основной и дополнительной (`Photo.team` и
    `Photo.extra_teams`), поэтому справочник собирается из обеих связей:
    иначе фото с дополнительной командой отбиралось бы фильтром, которого
    нет в списке.

    Две выборки сливаются в Python: у связей разные имена колонок, и общий
    `order_by` по объединению назвал бы только одну из них. Сортировка —
    по названию, при равенстве по slug: список должен быть один и тот же
    при каждом открытии страницы.
    """
    rows = list(
        queryset.filter(team__isnull=False).values_list("team__slug", "team__name")
    )
    rows += list(
        queryset.filter(extra_teams__isnull=False).values_list(
            "extra_teams__slug", "extra_teams__name"
        )
    )
    return sorted(set(rows), key=lambda pair: (pair[1], pair[0]))


def identify_filters(request):
    """Выборка с фильтром по команде.

    Невалидный slug считается неприменённым фильтром, как в каталоге:
    опечатка в ссылке не должна выглядеть как «ничего не найдено».
    """
    base = identify_photos()
    pairs = _team_pairs(base)
    wanted = (request.GET.get("team") or "").strip()
    selected = wanted if any(slug == wanted for slug, _name in pairs) else ""

    options = tuple(
        TeamOption(value=slug, label=name, selected=slug == selected)
        for slug, name in pairs
    )

    queryset = (
        base.filter(Q(team__slug=selected) | Q(extra_teams__slug=selected)).distinct()
        if selected
        else base
    )

    query = QueryDict("", mutable=True)
    if selected:
        query["team"] = selected

    return IdentifyFilters(
        queryset=queryset,
        options=options,
        selected=selected,
        reset_url=request.path,
        query=query,
    )
