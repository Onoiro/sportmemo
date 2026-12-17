"""Варианты имён человека: материал для поиска и слияния дубликатов.

Правило добавления и снятия живёт здесь, а не в форме и не в
представлении: форма на шаге 2 одна, но карточка человека и страница
поиска обязаны отвечать одинаково. Дубль существующего варианта и
совпадение с полным именем не считаются ошибкой: человек мог не знать,
что вариант уже есть, и красная строка под полем только мешала бы.

Существующие `PersonName` не перетираются: вид и примечание человек
подписал сам, и общее поле «через запятую» их бы стёрло. Новые получают
вид «другое написание» и пустое примечание.
"""

from django.db import IntegrityError

from apps.catalog.models import NameKind, PersonName
from apps.catalog.person_rules import can_edit_person

# Десяти прозвищ и написаний хватает человеку с долгой карьерой;
# предел защищает карточку от мусора и случайной вставки списка.
MAX_PERSON_NAMES = 10


def split_other_names(value) -> list[str]:
    """Разобрать поле «Другие имена»: запятая, пробелы, без повторов.

    Повторы сравниваются без учёта регистра: «Ваня» и «ваня» —
    один и тот же вариант, и две записи только мешали бы слиянию.
    """
    seen = set()
    values = []
    for raw in (value or "").split(","):
        part = raw.strip()
        if not part:
            continue
        key = part.casefold()
        if key in seen:
            continue
        seen.add(key)
        values.append(part)
    return values


def new_name_values(person, values) -> list[str]:
    """Значения, из которых стоит создавать `PersonName`.

    Отбрасываются повтор существующего варианта (без учёта регистра)
    и совпадение с полным именем человека: вариант — материал для поиска,
    и дубль полного имени только мешал бы слиянию.
    """
    existing = {
        value.casefold() for value in person.names.values_list("value", flat=True)
    }
    full_name = (person.full_name or "").strip().casefold()
    result = []
    for value in values:
        value = (value or "").strip()
        if not value:
            continue
        key = value.casefold()
        if key == full_name or key in existing:
            continue
        existing.add(key)
        result.append(value)
    return result


def add_person_names(person, values) -> list[PersonName]:
    """Создать недостающие варианты имени; возвращает созданные.

    Предел проверяет форма, но сервис тоже останавливается на нём:
    прямой вызов не должен обойти правило, которое знает страница.
    """
    room = MAX_PERSON_NAMES - person.names.count()
    if room <= 0:
        return []
    created = []
    for value in new_name_values(person, values)[:room]:
        try:
            created.append(
                PersonName.objects.create(
                    person=person,
                    value=value,
                    kind=NameKind.ALT_SPELLING,
                    note="",
                )
            )
        except IntegrityError:
            # Два одновременных клика: `UniqueConstraint` поймал второй,
            # и это не ошибка человека.
            continue
    return created


def remove_person_name(person, name) -> bool:
    """Снять вариант имени.

    Вариант ищется вместе с человеком у вызывающего, здесь только защита
    от чужой строки: номер угадывается по порядку.
    """
    if name.person_id != person.pk:
        return False
    name.delete()
    return True


def can_remove_name(user, person) -> bool:
    """Может ли пользователь снимать варианты имени.

    Автор, модератор, владелец и доверенный на опубликованном — то же
    право, что на полную правку карточки: снятие варианта меняет поиск
    человека, а вкладчик только добавляет.
    """
    return can_edit_person(user, person)
