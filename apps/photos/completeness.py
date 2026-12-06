"""Правило «какие сведения фото ещё пусты».

Форма дополнения, ссылка на странице фото и будущий блок «Чего не хватает»
обязаны отвечать одинаково. Если каждая точка решает сама, что считать
пустым, они разойдутся на первом же изменении: форма покажет поле, которое
ссылка уже не считает пропуском.

Модуль не делает запросов к базе и смотрит только поля уже загруженного
фото. Публичность и права здесь не проверяются: это отдельное правило.

Отмеченные люди — это флаг `has_people`, а не запрос к `photo_persons`:
модуль остаётся чистым, а загруженные связи считает вызывающий код.
`incomplete_q()` — SQL-копия того же правила для страницы помощи; она
требует аннотации `has_people`, потому что это не колонка модели.
"""

from dataclasses import dataclass

from django.db.models import Q
from django.utils.translation import gettext_lazy as _


@dataclass(frozen=True)
class MissingItem:
    """Один пустой пункт: ключ для формы и готовая подпись."""

    key: str
    label: str


MISSING_LABELS = {
    "year": _("Год"),
    "team": _("Команда"),
    "event": _("Событие"),
    "caption": _("Подпись"),
    "source": _("Источник"),
}

# Порядок пунктов задаёт порядок полей в форме дополнения: от главного
# к дополнительному, а не от порядка колонок в модели.
MISSING_KEYS = tuple(MISSING_LABELS)

# Люди стоят отдельно от полей данных: их дополняют в другом блоке (6.2),
# и форма снимка про них ничего не знает. Поэтому пункт не входит в
# `MISSING_KEYS` и не появляется, пока флаг `has_people` не скажет,
# что отмеченных людей нет.
PEOPLE_KEY = "people"
PEOPLE_LABEL = _("Люди на фото")


def is_filled(photo, key: str) -> bool:
    """Заполнено ли сведение `key` у фото.

    Пустая строка и строка из пробелов — не заполнение: человек мог
    случайно нажать пробел, и форма не должна считать такой текст данными.
    """
    if key == "year":
        return photo.year is not None
    if key == "team":
        return photo.team_id is not None
    if key == "event":
        return photo.event_id is not None
    if key == "caption":
        # У фото одно пользовательское текстовое поле, но у старых снимков
        # текст лежит в заголовке: для читателя это та же подпись, и
        # правило обязано совпадать с `Photo.display_caption`.
        return bool(photo.display_caption)
    if key == "source":
        # `source_note` здесь не участвует: это уточнение к источнику,
        # и без происхождения `source_display()` его не покажет.
        return photo.source_id is not None or bool(photo.source_origin)
    raise ValueError(f"Unknown completeness key: {key}")


def missing_items(photo, *, has_people: bool = True) -> list[MissingItem]:
    """Пустые пункты в порядке формы.

    `has_people` — «на фото уже есть отмеченные люди». Значение по умолчанию
    `True` оставляет прежнее поведение формы и страницы дополнения: там про
    людей ничего не спрашивают. Блок «Чего не хватает» передаёт реальный
    флаг, и только тогда в списке появляется пункт «Люди на фото».
    """
    items = [
        MissingItem(key=key, label=MISSING_LABELS[key])
        for key in MISSING_KEYS
        if not is_filled(photo, key)
    ]
    if not has_people:
        items.append(MissingItem(key=PEOPLE_KEY, label=PEOPLE_LABEL))
    return items


def is_incomplete(photo, *, has_people: bool = True) -> bool:
    """Есть ли у фото хоть одно пустое сведение."""
    return bool(missing_items(photo, has_people=has_people))


def empty_fields_q() -> Q:
    """Пустые поля данных в терминах ORM (без людей).

    SQL-копия `is_filled()`. Пустой текст проверяется регулярным выражением,
    а не равенством пустой строке: Python-правило делает `.strip()` и считает
    строку из пробелов незаполненной, поэтому SQL обязан считать так же.
    Текст считается заполненным, если непуста подпись **или** заголовок:
    у старых фото описание осталось в заголовке, и `display_caption`
    показывает именно его. `taken_date` в правиле нет: поле больше не
    спрашивается у человека и остаётся историческим.
    """
    return (
        Q(year__isnull=True)
        | Q(team__isnull=True)
        | Q(event__isnull=True)
        | (Q(source__isnull=True) & Q(source_origin=""))
        | (Q(caption__regex=r"^\s*$") & Q(title__regex=r"^\s*$"))
    )


def incomplete_q() -> Q:
    """Пустые поля или нет отмеченных людей.

    Выборка обязана быть аннотирована `with_people_flag()`:
    `has_people` — аннотация, а не колонка, и без неё Django поднимет
    `FieldError`. Так ошибка видна сразу, а не превращается в тихо
    неверный отбор.
    """
    return empty_fields_q() | Q(has_people=False)
