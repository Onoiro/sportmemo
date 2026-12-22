"""Хелперы публичных выборок и пагинации.

Правило проекта: наружу отдаём только опубликованное, без удалённых и слитых
объектов. Здесь живут общие точки входа в это правило, чтобы каждая страница
не собирала цепочку `public.published()` по-своему.
"""

from django.core.paginator import Paginator
from django.db.models import Count, Exists, OuterRef, Q
from django.http import Http404
from django.utils.translation import ngettext

from apps.core.models import Sport, Status

# Размер порции галереи и порядок карточек. Общие для всех страниц
# с галереей: разойдутся — вторая страница начнёт пропускать
# или повторять фотографии.
PHOTO_PAGE_SIZE = 24
PHOTO_ORDERING = ("-created_at",)


def photos_count():
    """Аннотация «сколько видимых фото привязано к объекту».

    Статус проверяется в самой аннотации: счётчик не должен учитывать
    черновики. `distinct=True` обязателен — без него `Count` по обратной
    связи размножает строки. Живёт здесь, а не в `catalog/views.py`: ту же
    аннотацию использует страница года, и общая точка не даёт двум счётчикам
    разойтись.
    """
    return Count(
        "photos",
        filter=Q(
            photos__status=Status.PUBLISHED,
            photos__deleted_at__isnull=True,
        ),
        distinct=True,
    )


def team_photos_count():
    """Аннотация «сколько видимых фото у команды».

    Команда бывает основной и дополнительной (`Photo.team` и
    `Photo.extra_teams`), и счётчик обязан учитывать обе связи: иначе
    страница команды показывала бы карточки, которых нет в числе, и наоборот.

    Два `Count` складываются без двойного счёта: у фото ровно одна основная
    команда, а команда не может быть одновременно основной и дополнительной
    (правило сервиса `apps/photos/teams.py`). `distinct=True` обязателен:
    две связи дают перекрёстное произведение строк.

    `Count("pk", ...)` здесь не годится — он считает команды, а не фото.
    """
    main = Q(photos__status=Status.PUBLISHED, photos__deleted_at__isnull=True)
    extra = Q(
        extra_photos__status=Status.PUBLISHED,
        extra_photos__deleted_at__isnull=True,
    )
    return Count("photos", filter=main, distinct=True) + Count(
        "extra_photos", filter=extra, distinct=True
    )


def visible_photos():
    """Фото, разрешённые к публичному показу.

    Публичные выборки идут через `public`, а не через менеджер по умолчанию:
    иначе в выдачу попадут удалённые и слитые объекты.

    Модель импортируется внутри функции: `shortcuts` не должен тянуть модели
    приложений на уровне модуля, иначе легко получить цикл `core` ↔ `photos`.
    """
    from apps.photos.models import Photo

    return Photo.public.published()


def visible_people():
    """Люди, разрешённые к публичному показу.

    Та же точка входа, что у фото: `public.published()` отсекает черновики,
    скрытых, отклонённых, удалённых и слитых. Модель импортируется внутри
    функции, чтобы не создать цикл `core` ↔ `catalog`.
    """
    from apps.catalog.models import Person

    return Person.public.published()


def with_people_flag(queryset):
    """Подготовка карточек галереи: флаг людей и команды фото.

    «Нет отмеченных людей» выражается один раз — здесь, а `incomplete_q()`
    фильтрует по имени аннотации. Вторая копия `Exists` в правиле неполноты
    разошлась бы с первой.

    Команды предвыбираются здесь же: `Photo.teams_summary` на карточке
    проходит по `photo_teams`, и без предвыборки каждая карточка сделала бы
    свой запрос. Это общая точка подготовки карточек, поэтому и цена одна
    на страницу, а не на карточку.

    В `visible_photos()` ни аннотации, ни предвыборки нет намеренно: счётчики
    архива и карта сайта карточек не выводят, а подзапрос на каждой строке —
    лишняя работа. Их добавляют страницы, которые выводят карточки.

    Модели импортируются внутри функции по тому же правилу, что
    в `visible_photos()`: `shortcuts` не тянет модели приложений на уровне
    модуля.
    """
    from apps.photos.models import PhotoPerson

    return queryset.annotate(
        has_people=Exists(PhotoPerson.objects.filter(photo=OuterRef("pk")))
    ).prefetch_related("photo_teams__team")


def archive_stats():
    """Счётчики архива для табло главной и списка годов.

    Табло показывает четыре показателя: команды, фото, люди и годы.
    «Лет» — число уникальных годов среди видимых фото, а не диапазон:
    в архиве есть провалы, и диапазон их скрывает. Подписи склоняются
    по числу через `ngettext` здесь же, а шаблон печатает готовое.
    """
    from apps.catalog.models import Team

    teams = Team.public.published().count()
    photos = visible_photos().count()
    people = visible_people().count()
    years = (
        visible_photos()
        .exclude(year__isnull=True)
        .values("year")
        .annotate(total=Count("year"))
        .count()
    )
    return {
        "teams": teams,
        "photos": photos,
        "people": people,
        "years": years,
        "labels": {
            "teams": ngettext("команда", "команды", teams),
            "photos": ngettext("фото", "фото", photos),
            "people": ngettext("человек", "человека", people),
            "years": ngettext("год", "года", years),
        },
    }


def default_sport():
    """Вид спорта по умолчанию для объектов, создаваемых пользователем.

    Продукт односпортный: выбора вида спорта в интерфейсе нет, но схема
    мультиспортная, и поле `sport` обязательное. Пока спортов несколько,
    «по умолчанию» — первый активный по порядку сортировки.

    Возвращает `None`, если активных видов спорта нет: вызывающая сторона
    должна показать понятное сообщение, а не падать на пустом значении.
    """
    return Sport.objects.filter(is_active=True).order_by("sort_order", "name").first()


def paginate(request, queryset, per_page):
    """Единая точка пагинации.

    Нечисловой или выходящий за границы номер страницы не роняет страницу:
    `Paginator.get_page` отдаёт первую или последнюю.
    """
    return Paginator(queryset, per_page).get_page(request.GET.get("page"))


def _is_publicly_visible(obj):
    """Опубликован ли объект.

    Права на фото здесь не проверяются: ответственность за контент несёт
    автор (решение 2.1), а `rights_confirmed` — исторический флаг для
    админки.
    """
    return bool(getattr(obj, "is_published", False))


def _is_owner(obj, user):
    """Создал ли объект этот пользователь (`created_by` / `uploaded_by`)."""
    for field in ("created_by", "uploaded_by"):
        owner_id = getattr(obj, f"{field}_id", None)
        if owner_id is not None and owner_id == user.pk:
            return True
    return False


def _can_moderate(user, obj):
    """Может ли пользователь решать по объекту (с учётом вида спорта).

    Обёртка через `getattr`: хелпер вызывают и с заглушкой запроса в тестах,
    а `shortcuts` не должен требовать полноценного `User`.
    """
    checker = getattr(user, "can_moderate", None)
    return bool(checker(obj)) if checker else False


class RedirectToCanonical(Exception):
    """Объект слит с дубликатом: страница должна отдать 301 на канон.

    Исключение, а не пара «объект и адрес»: страниц, которые умеют
    редиректить слитое, пока одна, и остальные про этот исход знать
    не должны.
    """

    def __init__(self, url):
        super().__init__(url)
        self.url = url


def _canonical_or_404(model, **lookup):
    """Канон слитого объекта или `Http404`.

    Поиск идёт через `objects`, а не `public`: `merge_into()` помечает
    источник удалённым, и в `public` его уже нет. Канон проверяется тем же
    правилом, что публичная выдача, — иначе 301 вёл бы на 404. Объект без
    слияния и битая цепочка тоже дают 404: редиректить некуда.
    """
    try:
        obj = model.objects.get(**lookup)
    except model.DoesNotExist as exc:
        raise Http404("Объект не найден") from exc

    canonical = obj.get_canonical()
    if canonical is None or canonical.pk == obj.pk:
        raise Http404("Объект не найден")

    if not _is_publicly_visible(canonical) or getattr(canonical, "is_deleted", False):
        raise Http404("Объект не найден")

    return canonical


def get_visible_or_404(model, *, request=None, follow_merged=False, **lookup):
    """Отдать объект из `public` или поднять `Http404`.

    Неопубликованный объект показывается только автору и модератору: остальным
    он отдаёт 404, чтобы черновик не утекал по прямой ссылке. Модель приходит
    параметром — так `shortcuts` не импортирует модели приложений и не создаёт
    циклов между `core` и `catalog`/`photos`.

    `follow_merged=True` — для страниц, ссылку на которые могли разослать:
    слитый дубликат не исчезает, а отдаёт `RedirectToCanonical`. Флаг выключен
    по умолчанию: команда и событие по-прежнему отдают 404.
    """
    try:
        obj = model.public.get(**lookup)
    except model.DoesNotExist as exc:
        if follow_merged:
            raise RedirectToCanonical(
                _canonical_or_404(model, **lookup).get_absolute_url()
            ) from exc
        raise Http404("Объект не найден") from exc

    if _is_publicly_visible(obj):
        return obj

    user = getattr(request, "user", None)
    if (
        user is not None
        and user.is_authenticated
        and (_is_owner(obj, user) or _can_moderate(user, obj))
    ):
        return obj

    raise Http404("Объект не найден")
