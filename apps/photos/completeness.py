"""Правило «какие сведения фото ещё пусты».

Форма дополнения, ссылка на странице фото и будущий блок «Чего не хватает»
обязаны отвечать одинаково. Если каждая точка решает сама, что считать
пустым, они разойдутся на первом же изменении: форма покажет поле, которое
ссылка уже не считает пропуском.

Модуль не делает запросов к базе и смотрит только поля уже загруженного
фото. Публичность и права здесь не проверяются: это отдельное правило.
"""

from dataclasses import dataclass

from django.utils.translation import gettext_lazy as _


@dataclass(frozen=True)
class MissingItem:
    """Один пустой пункт: ключ для формы и готовая подпись."""

    key: str
    label: str


MISSING_LABELS = {
    "year": _("Год"),
    "taken_date": _("Дата съёмки"),
    "team": _("Команда"),
    "event": _("Событие"),
    "title": _("Заголовок"),
    "caption": _("Подпись"),
    "source": _("Источник"),
}

# Порядок пунктов задаёт порядок полей в форме дополнения: от главного
# к дополнительному, а не от порядка колонок в модели.
MISSING_KEYS = tuple(MISSING_LABELS)


def is_filled(photo, key: str) -> bool:
    """Заполнено ли сведение `key` у фото.

    Пустая строка и строка из пробелов — не заполнение: человек мог
    случайно нажать пробел, и форма не должна считать такой текст данными.
    """
    if key == "year":
        return photo.year is not None
    if key == "taken_date":
        return photo.taken_date is not None
    if key == "team":
        return photo.team_id is not None
    if key == "event":
        return photo.event_id is not None
    if key == "title":
        return bool((photo.title or "").strip())
    if key == "caption":
        return bool((photo.caption or "").strip())
    if key == "source":
        # `source_note` здесь не участвует: это уточнение к источнику,
        # и без происхождения `source_display()` его не покажет.
        return photo.source_id is not None or bool(photo.source_origin)
    raise ValueError(f"Unknown completeness key: {key}")


def missing_items(photo) -> list[MissingItem]:
    """Пустые пункты в порядке формы."""
    return [
        MissingItem(key=key, label=MISSING_LABELS[key])
        for key in MISSING_KEYS
        if not is_filled(photo, key)
    ]


def is_incomplete(photo) -> bool:
    """Есть ли у фото хоть одно пустое сведение."""
    return bool(missing_items(photo))
