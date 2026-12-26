"""Правила правки и дополнения сведений о человеке.

Страница правки, страница дополнения, кнопки на странице человека и блок
«Чего не хватает» обязаны отвечать одинаково. Если каждая точка решает сама,
кто вправе править и что считается пустым, они разойдутся на первом же
изменении: форма покажет поле, которое страница уже не считает пропуском.

Публичность человека проверяется здесь, а не в шаблоне: `Person.public`
отсекает удалённых и слитых, а посторонним представления отдают 404, а не
403 — существование чужого черновика не раскрываем.
"""

from dataclasses import dataclass

from django.http import Http404
from django.utils.translation import gettext_lazy as _

from apps.catalog.models import Person
from apps.core.models import Status
from apps.core.shortcuts import visible_photos


@dataclass(frozen=True)
class MissingItem:
    """Один пустой пункт: ключ для формы и готовая подпись."""

    key: str
    label: str


MISSING_LABELS = {
    "last_name": _("Фамилия"),
    "birth_year": _("Год рождения"),
    "teams": _("Команды"),
    "names": _("Варианты имени"),
    "photos": _("Фотографии"),
}

# Порядок пунктов задаёт порядок блоков на странице: от главного
# к дополнительному, а не от порядка колонок в модели.
MISSING_KEYS = tuple(MISSING_LABELS)

# Поля, которые вкладчик заполняет в форме дополнения. Команды и варианты
# имён сюда не входят: у них свои блоки, и правило добавления у них своё.
CONTRIBUTE_FIELD_ORDER = ("last_name", "middle_name", "birth_year")

FILLED_LABELS = {
    "last_name": _("Фамилия"),
    "middle_name": _("Отчество"),
    "birth_year": _("Год рождения"),
}


@dataclass(frozen=True)
class FilledItem:
    """Одно уже заполненное сведение: ключ, подпись и значение."""

    key: str
    label: str
    value: str


def is_person_owner(user, person) -> bool:
    """Владелец ли пользователь карточки человека.

    Связь «это я» — `User.person`, отдельная от роли модератора и
    доверия: владелец правит свою карточку, но не видит чужого
    черновика и не открывает фамилию несовершеннолетнего.
    """
    if user is None or not user.is_authenticated:
        return False
    if person is None:
        return False
    return user.person_id == person.pk


def can_edit_person(user, person) -> bool:
    """Может ли пользователь править сведения о человеке.

    Правит автор (`created_by`), модератор и владелец карточки. Доверенный
    правит только опубликованную карточку без живого владельца: если
    человек подтвердил «это я», витрину и сведения его карточки посторонний
    не меняет. Анонимизированный и неактивный аккаунт владельцем не
    считается (`Person.owner_user` возвращает `None`). Дополнение пустых
    полей остаётся в `can_contribute_person()`.
    `Person` не привязан к виду спорта, поэтому `can_moderate()` отвечает
    «можно» любому модератору — инвариант № 1. Правило одно с правкой
    команды и события: своя копия здесь разошлась бы с `can_edit`.
    """
    if user is None or not user.is_authenticated:
        return False
    if is_person_owner(user, person):
        return True
    # Импорт внутри функции: `catalog.views` сам импортирует этот модуль,
    # и импорт на уровне модуля дал бы цикл.
    from apps.catalog.views import can_edit

    if can_edit(user, person):
        return True
    return bool(user.is_trusted) and person.is_published and person.owner_user is None


def can_view_person(user, person) -> bool:
    """Можно ли дать ссылку на страницу человека этому пользователю.

    Опубликованную карточку видят все, черновик — только автор и модератор
    (то же условие, что у `get_visible_or_404()`). Скрытая и отклонённая
    карточки остаются текстом: это решение модератора, и ссылка в блоке
    людей не должна выглядеть приглашением. Ссылка на черновик, который
    смотрящему не открывается, вела бы на 404.
    """
    if person.is_deleted:
        return False
    if person.is_published:
        return True
    if person.status != Status.DRAFT:
        return False
    if user is None or not user.is_authenticated:
        return False
    return person.created_by_id == user.pk or user.can_moderate(person)


def can_contribute_person(user, person) -> bool:
    """Может ли пользователь дополнить пустые сведения о человеке.

    Опубликованного человека дополняет любой вошедший: знание «это Петров,
    1971 год» чаще есть у другого человека, а не у заведшего карточку.
    Черновик — только автор, модератор и владелец, как и правка:
    посторонним представление отдаёт 404.

    Объект для проверки берётся из `Person.public`: удалённого и слитого
    человека не дополняет никто. Заполненное поле вкладчик не меняет —
    это решает форма, а не право.
    """
    if user is None or not user.is_authenticated:
        return False
    if can_edit_person(user, person):
        return True
    return person.is_published


def can_change_visibility(user, person) -> bool:
    """Может ли пользователь менять видимость имени.

    Только модератор: видимость — это и есть защита несовершеннолетних
    (инвариант № 8), и вкладчик не должен открывать фамилию сам.
    """
    if user is None or not user.is_authenticated:
        return False
    return user.can_moderate(person)


def can_set_avatar(user, person) -> bool:
    """Может ли пользователь поставить главное фото человеку.

    Автор, модератор и владелец — как при правке. Доверенный — только на
    опубликованном человеке без живого владельца: это правило уже в
    `can_edit_person`, и своя копия здесь разошлась бы с ним при изменении.
    """
    return can_edit_person(user, person)


def person_missing_items(person) -> list[MissingItem]:
    """Что можно дополнить в карточке человека.

    Фамилия и год рождения считаются пропуском только при полной видимости
    имени: при «только имя» вкладчик их не заполняет, и подсказка звала бы
    его в поле, которого форма не покажет. Фотографии проверяются по
    публичной выборке: черновик и удалённый снимок не делают карточку полной.
    """
    items = []
    if person.is_full_name_public and not person.last_name:
        items.append(MissingItem("last_name", MISSING_LABELS["last_name"]))
    if person.is_full_name_public and person.birth_year is None:
        items.append(MissingItem("birth_year", MISSING_LABELS["birth_year"]))
    # Импорт внутри функции: `person_teams` сам импортирует этот модуль.
    from apps.catalog.person_teams import person_photo_teams

    if not person.memberships.exists() and not person_photo_teams(person).exists():
        items.append(MissingItem("teams", MISSING_LABELS["teams"]))
    if not person.names.exists():
        items.append(MissingItem("names", MISSING_LABELS["names"]))
    if not visible_photos().filter(photo_persons__person=person).exists():
        items.append(MissingItem("photos", MISSING_LABELS["photos"]))
    return items


def is_person_incomplete(person) -> bool:
    """Есть ли у человека пустые сведения, которые можно дополнить."""
    return bool(person_missing_items(person))


def contribute_fields(person) -> list[str]:
    """Поля формы дополнения в порядке показа.

    При «только имя» список пуст: фамилия, отчество и год рождения
    участвуют в правиле видимости, и открыть их может только модератор
    через полную правку. Заполненное поле не показывается: вкладчик
    дополняет, а не переписывает.
    """
    if not person.is_full_name_public:
        return []
    values = {
        "last_name": person.last_name,
        "middle_name": person.middle_name,
        "birth_year": person.birth_year,
    }
    return [key for key in CONTRIBUTE_FIELD_ORDER if values[key] in (None, "")]


def filled_items(person) -> list[FilledItem]:
    """Что уже указано в карточке — для блока «Уже указано».

    Вкладчик видит заполненное сведениями, а не полями формы: изменить
    их он не вправе. При «только имя» список пуст — фамилия, отчество
    и год рождения участвуют в правиле видимости (инвариант № 8).
    """
    if not person.is_full_name_public:
        return []
    values = {
        "last_name": person.last_name,
        "middle_name": person.middle_name,
        "birth_year": (str(person.birth_year) if person.birth_year is not None else ""),
    }
    return [
        FilledItem(key, FILLED_LABELS[key], values[key])
        for key in CONTRIBUTE_FIELD_ORDER
        if values[key]
    ]


def get_editable_person_or_404(request, slug) -> Person:
    """Человек для правки или 404.

    Объект берётся из `Person.public` (без удалённых и слитых), право
    проверяется отдельно: удалённую карточку не должен править даже автор.
    Общий `get_editable_or_404()` здесь не подходит: он делает
    `select_related("sport")`, а у `Person` нет вида спорта.
    """
    try:
        person = Person.public.select_related("user").get(slug=slug)
    except Person.DoesNotExist as exc:
        raise Http404("Человек не найден") from exc

    if not can_edit_person(request.user, person):
        raise Http404("Человек не найден")
    return person


def get_contributable_person_or_404(request, slug) -> Person:
    """Человек для дополнения или 404.

    Правило то же, что у полной правки, но шире: опубликованного человека
    дополняет любой вошедший. Черновик посторонним отдаёт 404, а не 403 —
    существование чужой карточки не раскрываем.
    """
    try:
        person = Person.public.get(slug=slug)
    except Person.DoesNotExist as exc:
        raise Http404("Человек не найден") from exc

    if not can_contribute_person(request.user, person):
        raise Http404("Человек не найден")
    return person


def get_avatar_person_or_404(request, slug) -> Person:
    """Человек, которому можно поставить главное фото, или 404.

    Право своё (`can_set_avatar`), поэтому и хелпер отдельный: страница
    правки открыта шире, а витрину карточки меняет узкий круг. Объект
    берётся из `Person.public`: удалённой карточке главное фото не ставит
    никто. Посторонним — 404, а не 403.
    """
    try:
        person = Person.public.select_related("user").get(slug=slug)
    except Person.DoesNotExist as exc:
        raise Http404("Человек не найден") from exc

    if not can_set_avatar(request.user, person):
        raise Http404("Человек не найден")
    return person
