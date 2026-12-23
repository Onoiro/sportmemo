"""Амплуа в карьере человека: список, разбор и нормализация.

В бейсболе человек за сезон часто играет на нескольких позициях, поэтому
одна строка карьеры хранит несколько амплуа через запятую. Правило
разбора и нормализации одно и живёт здесь: модель, сервисы членства,
форма и админка берут его отсюда, а не собирают вторую копию.

Модуль импортирует только `gettext`, чтобы модель могла импортировать
его без цикла с `person_teams`.
"""

from django.utils.translation import gettext_lazy as _

# Предел строки позиции: десять известных амплуа занимают около 80
# символов, плюс свободный текст. Модель берёт это же значение для
# `max_length`, а `positions_label()` обрезает строку под предел, чтобы
# сохранение не падало ошибкой базы.
MAX_POSITION_LENGTH = 200

# Значение позиции «другое»: сама позиция при этом вводится текстом.
POSITION_OTHER = "other"

# Список амплуа для формы и подсказок. Бейсбольная специфика остаётся
# текстом в `TeamMembership.position` (инвариант № 2): колонки под неё
# нет, и значения хранятся так, как их видит человек. Позиции записаны
# по-английски, как принято в бейсболе: «pitcher», «1st base», «DH».
# Последний пункт — «другое» с текстовым полем рядом: позиций в бейсболе
# больше, чем в списке, и запрещать свободный текст нельзя.
POSITION_CHOICES = (
    ("pitcher", "pitcher"),
    ("catcher", "catcher"),
    ("1st base", "1st base"),
    ("2nd base", "2nd base"),
    ("3rd base", "3rd base"),
    ("shortstop", "shortstop"),
    ("left field", "left field"),
    ("center field", "center field"),
    ("right field", "right field"),
    ("DH", "DH"),
    (POSITION_OTHER, _("другое")),
)

POSITION_VALUES = {value for value, _label in POSITION_CHOICES}

# Известные амплуа без «другого»: оно не позиция, а пометка «введу
# текстом», и канонизировать его нечего.
_KNOWN_ORDER = [value for value, _label in POSITION_CHOICES if value != POSITION_OTHER]
_CANONICAL = {value.casefold(): value for value in _KNOWN_ORDER}


def split_positions(value) -> list[str]:
    """Разбить значение на отдельные позиции.

    Принимает строку или последовательность строк; запятая — разделитель,
    пустые куски отбрасываются.
    """
    if value is None:
        return []
    if isinstance(value, str):
        parts = value.split(",")
    else:
        parts = []
        for item in value:
            parts.extend(str(item).split(","))
    return [part.strip() for part in parts if part.strip()]


def normalize_positions(value) -> list[str]:
    """Нормализовать позиции: канон написания, порядок, без дублей.

    Известные амплуа приводятся к написанию из `POSITION_CHOICES` и идут
    в порядке списка; незнакомые остаются текстом после них в порядке
    ввода. Пустые отбрасываются, дубли — по регистронезависимому ключу.
    """
    known: list[str] = []
    unknown: list[str] = []
    seen: set[str] = set()
    for part in split_positions(value):
        key = part.casefold()
        if key in seen:
            continue
        seen.add(key)
        if key in _CANONICAL:
            known.append(_CANONICAL[key])
        else:
            unknown.append(part)
    known.sort(key=_KNOWN_ORDER.index)
    return known + unknown


def positions_label(value) -> str:
    """Строка для хранения и показа: нормализованные позиции через запятую.

    Если строка длиннее `MAX_POSITION_LENGTH`, позиции отбрасываются
    с конца: ошибка базы хуже, чем потеря хвоста списка.
    """
    values = normalize_positions(value)
    while values and len(", ".join(values)) > MAX_POSITION_LENGTH:
        values.pop()
    return ", ".join(values)
