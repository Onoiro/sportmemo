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
    """Пары «slug, название» команд, у которых есть неполные фото."""
    return list(
        queryset.filter(team__isnull=False)
        .values_list("team__slug", "team__name")
        .order_by("team__name", "team__slug")
        .distinct()
    )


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

    queryset = base.filter(team__slug=selected) if selected else base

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
