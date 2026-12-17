"""Представления публичного каталога.

Списки и страницы команд, событий и людей, а также создание и правка команды
зарегистрированным пользователем.
"""

from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import F, Prefetch, Q
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext_lazy as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods

from apps.catalog.filters import event_filters, team_filters
from apps.catalog.forms import EventForm, TeamForm
from apps.catalog.models import Event, Person, Team, TeamMembership
from apps.catalog.person_forms import (
    PersonContributeForm,
    PersonEditForm,
    PersonMembershipForm,
    PersonNameForm,
)
from apps.catalog.person_rules import (
    can_change_visibility,
    can_contribute_person,
    can_edit_person,
    get_avatar_person_or_404,
    get_contributable_person_or_404,
    get_editable_person_or_404,
    person_missing_items,
)
from apps.catalog.person_teams import (
    can_add_membership,
    can_remove_membership,
    career_entries,
    membership_limit_reached,
    remove_membership,
)
from apps.catalog.roster import memberships_in_year, roster_years
from apps.comments.services import comments_context
from apps.core.auth import post_action, safe_next
from apps.core.schema import compact, event_schema, person_schema, team_schema
from apps.core.seo import page_meta
from apps.core.shortcuts import (
    PHOTO_ORDERING,
    PHOTO_PAGE_SIZE,
    default_sport,
    get_visible_or_404,
    paginate,
    photos_count,
    visible_photos,
    with_people_flag,
)
from apps.moderation.reports import resolve_author_reports
from apps.moderation.services import initial_status_for
from apps.photos.models import Photo

TEAM_PAGE_SIZE = 24
EVENT_PAGE_SIZE = 20
# Сколько человек показываем на странице команды без фильтра по году.
# Выбранный год показывается целиком: иначе фильтр отсекал бы людей,
# ради которых его и применили.
TEAM_ROSTER_PREVIEW = 12

# Подписи известных ключей `attributes`. Ключ, которого здесь нет, выводится
# как есть: набор атрибутов зависит от вида спорта и задаётся в админке.
ATTRIBUTE_LABELS = {
    "stage": _("Этап"),
    "score": _("Счёт"),
    "result": _("Результат"),
    "innings": _("Иннингов"),
    "teams": _("Команд"),
}

# Служебные ключи: в интерфейсе не показываются.
ATTRIBUTE_SERVICE_KEYS = {"demo"}


def attribute_items(attributes):
    """Атрибуты объекта парами «подпись, значение» для шаблона.

    `attributes` — JSONB без фиксированной схемы: служебные ключи прячем,
    известные подписываем, остальные выводим как есть. Списки склеиваем
    через запятую — таблицу произвольных значений в `dl` не уложить.
    """
    items = []
    for key, value in (attributes or {}).items():
        if key in ATTRIBUTE_SERVICE_KEYS:
            continue
        if isinstance(value, (list, tuple)):
            value = ", ".join(str(item) for item in value)
        items.append({"label": ATTRIBUTE_LABELS.get(key, key), "value": value})
    return items


def team_memberships(team):
    """Состав команды из опубликованных людей.

    Черновик человека в публичную выдачу не попадает, даже если он записан
    в команду. Срез здесь не делается: режимов показа два, и какой применить,
    решает представление.
    """
    return (
        team.memberships.filter(person__in=Person.public.published())
        .select_related("person")
        .order_by(
            F("year_from").desc(nulls_last=True),
            "person__last_name",
            "person__first_name",
        )
    )


def roster_fallback_year(team):
    """Последний год, известный по команде.

    Нужен незакрытым периодам: человек с `year_from` и пустым `year_to`
    числится в команде до этого года. Считается по членствам и событиям
    команды: у молодой команды без событий верхней границей останется
    год начала членства, и это лучше, чем «до сегодняшнего дня».
    """
    years = [
        year
        for year in team.memberships.values_list("year_from", "year_to")
        for year in year
        if year
    ]
    years += [
        year for year in team.event_teams.values_list("event__year", flat=True) if year
    ]
    return max(years) if years else None


def roster_year(request, years):
    """Год фильтра состава, если он есть в списке доступных.

    Неизвестный или нечисловой параметр считается неприменённым фильтром:
    опечатка в ссылке не должна давать пустую страницу.
    """
    value = request.GET.get("year")
    try:
        year = int(value)
    except (TypeError, ValueError):
        return None
    return year if year in years else None


def safe_next_url(request):
    """Адрес возврата из формы команды.

    Принимаем только относительный путь: открытый редирект на чужой сайт —
    известная уязвимость фишинга. Абсолютный адрес нашего же сайта тоже
    отбрасываем — он не нужен, а проверка хоста зависела бы от прокси.
    """
    value = request.POST.get("next") or request.GET.get("next") or ""
    # Только путь от корня: «photos/upload/» браузер отсчитал бы от текущего
    # адреса и увёл бы человека на несуществующую страницу.
    if not value.startswith("/") or urlsplit(value).netloc:
        return ""
    if not url_has_allowed_host_and_scheme(
        value, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return ""
    return value


def next_with_team(url, team):
    """Адрес возврата с номером созданной команды.

    Форма фото принимает `?team=<pk>`: без этого человек вернулся бы
    в пустую форму и вводил название команды, которую только что завёл.
    """
    return next_with_param(url, "team", team.pk)


def next_with_param(url, key, value):
    """Добавить параметр к адресу возврата, сохранив остальные.

    Общий хелпер для команды и события: формы загрузки фото принимают
    `?team=` и `?event=`, и склеивать адрес в каждом представлении
    по-своему значит рано или поздно сломать кириллицу в slug.
    """
    parts = urlsplit(url)
    query = parse_qsl(parts.query, keep_blank_values=True)
    query.append((key, str(value)))
    return urlunsplit(
        (parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment)
    )


def initial_name(request):
    """Название из `?name=` для формы создания команды или события.

    Ссылка «создать с таким названием» стоит рядом с ошибкой «не удалось
    найти»: человек не должен вводить то же название второй раз
    и опечататься в нём.
    """
    value = (request.GET.get("name") or "").strip()
    # Ограничение поля: длинное значение всё равно обрезалось бы браузером,
    # но лучше не отдавать его в разметку целиком.
    return value[:300]


def can_edit(user, obj) -> bool:
    """Может ли пользователь править команду или событие.

    Правит автор и модератор своего вида спорта. Всем остальным — 404,
    а не 403: не раскрываем существование чужого черновика. Та же проверка,
    что в `get_visible_or_404`, — правила не должны расходиться.
    """
    if user is None or not user.is_authenticated:
        return False
    return user.can_moderate(obj) or obj.created_by_id == user.pk


def get_editable_or_404(request, model, slug, label):
    """Объект для правки или 404.

    Объект берётся из `public` (без удалённых и слитых), право проверяется
    отдельно: удалённую запись не должен править даже автор.
    """
    try:
        obj = model.public.select_related("sport").get(slug=slug)
    except model.DoesNotExist as exc:
        raise Http404(label) from exc

    if not can_edit(request.user, obj):
        raise Http404(label)
    return obj


@require_GET
def team_list(request):
    """Список опубликованных команд с фильтрами по городу и десятилетию.

    Фильтры разбирает `apps/catalog/filters.py`: там же живут справочники
    вариантов. Невалидное значение не применяется — опечатка в ссылке
    не должна давать пустую страницу.
    """
    filters = team_filters(request)
    context = {
        "page_obj": paginate(request, filters.queryset, TEAM_PAGE_SIZE),
        "filters": filters.panel,
        "meta": page_meta(
            request,
            title=_("Команды"),
            description=_(
                "Команды архива SportMemo: города, годы основания и фотографии."
            ),
            canonical_query=filters.query,
        ),
        "breadcrumbs": [
            {"url": reverse("core:home"), "label": _("Главная")},
            {"label": _("Команды")},
        ],
    }
    return render(request, "catalog/team_list.html", context)


@require_GET
def event_list(request):
    """Список опубликованных событий с фильтрами по году, типу и городу.

    `nulls_last=True` обязателен: в PostgreSQL при `DESC` события без года
    иначе оказались бы первыми. Порядок задаёт `event_filters()`.
    """
    filters = event_filters(request)
    context = {
        "page_obj": paginate(request, filters.queryset, EVENT_PAGE_SIZE),
        "filters": filters.panel,
        "meta": page_meta(
            request,
            title=_("События"),
            description=_("Турниры, серии и товарищеские встречи в архиве SportMemo."),
            canonical_query=filters.query,
        ),
        "breadcrumbs": [
            {"url": reverse("core:home"), "label": _("Главная")},
            {"label": _("События")},
        ],
    }
    return render(request, "catalog/event_list.html", context)


@require_GET
def team_detail(request, slug):
    """Страница команды: визитка, фотографии, события и состав.

    Состав можно отфильтровать по году (`?year=1994`): архив наполняется
    по чужим альбомам, и состав за конкретный год заведомо неполный, поэтому
    фильтр отвечает на вопрос «кто известен по этому году», а не показывает
    полный состав.

    Черновик, скрытое, отклонённое, удалённое и слитое отсеивает
    `get_visible_or_404`: автор и модератор видят страницу с плашкой,
    остальные получают 404.
    """
    team = get_visible_or_404(Team, request=request, slug=slug)
    # Хелпер отдаёт объект без предвыборки связей — перечитываем один раз,
    # чтобы шаблон не делал отдельный запрос за видом спорта.
    team = Team.public.select_related("sport").get(pk=team.pk)

    photos = with_people_flag(
        visible_photos().filter(Q(team=team) | Q(extra_teams=team)).distinct()
    ).select_related("team", "event")
    events = (
        Event.public.published()
        .filter(event_teams__team=team)
        .select_related("sport")
        .annotate(photos_total=photos_count())
        .order_by(F("year").desc(nulls_last=True), "name")
        .distinct()
    )
    # Состав — только из опубликованных людей: черновик человека в публичную
    # выдачу не попадает, даже если он записан в команду.
    memberships = list(team_memberships(team))
    fallback_year = roster_fallback_year(team)
    years = roster_years(memberships, fallback_year)
    selected_year = roster_year(request, years)
    if selected_year:
        # Выбранный год показываем целиком: срез отсекал бы людей, ради
        # которых фильтр и применили.
        roster = memberships_in_year(memberships, selected_year, fallback_year)
    else:
        roster = memberships[:TEAM_ROSTER_PREVIEW]

    context = {
        "team": team,
        "page_obj": paginate(
            request, photos.order_by(*PHOTO_ORDERING), PHOTO_PAGE_SIZE
        ),
        "events": events,
        "roster": roster,
        "roster_total": len(memberships),
        "roster_years": years,
        "selected_year": selected_year,
        "attribute_items": attribute_items(team.attributes),
        "can_edit": can_edit(request.user, team),
        "meta": page_meta(
            request,
            title=team.full_name,
            description=team.description
            or _("Команда «%(name)s» в архиве SportMemo.") % {"name": team.name},
            image=team.logo,
            image_alt=team.full_name,
            # Страницу черновика открывают только автор и модератор:
            # в поиске ей делать нечего.
            noindex=not team.is_published,
        ),
        # Разметка только у опубликованной команды: черновик открыт автору
        # и модератору, но поисковику в нём делать нечего.
        "jsonld_blocks": compact(
            team_schema(request, team) if team.is_published else None
        ),
        "breadcrumbs": [
            {"url": reverse("core:home"), "label": _("Главная")},
            {"url": reverse("catalog:team_list"), "label": _("Команды")},
            {"label": team.name},
        ],
        **comments_context(request, team),
    }
    return render(request, "catalog/team_detail.html", context)


@require_GET
def event_detail(request, slug):
    """Страница события: визитка, команды-участники и фотографии."""
    event = get_visible_or_404(Event, request=request, slug=slug)
    event = Event.public.select_related("sport").get(pk=event.pk)

    photos = with_people_flag(visible_photos().filter(event=event)).select_related(
        "team", "event"
    )
    # Команда-черновик остаётся в списке: её название выводится текстом,
    # ссылки на неопубликованную команду не будет.
    participants = event.event_teams.select_related("team")

    context = {
        "event": event,
        "page_obj": paginate(
            request, photos.order_by(*PHOTO_ORDERING), PHOTO_PAGE_SIZE
        ),
        "participants": participants,
        "attribute_items": attribute_items(event.attributes),
        "meta": page_meta(
            request,
            title=f"{event.name} ({event.year})" if event.year else event.name,
            description=event.description
            or _("Событие «%(name)s» в архиве SportMemo.") % {"name": event.name},
            noindex=not event.is_published,
        ),
        "jsonld_blocks": compact(
            event_schema(request, event) if event.is_published else None
        ),
        "can_edit": can_edit(request.user, event),
        "breadcrumbs": [
            {"url": reverse("core:home"), "label": _("Главная")},
            {"url": reverse("catalog:event_list"), "label": _("События")},
            {"label": event.name},
        ],
        **comments_context(request, event),
    }
    return render(request, "catalog/event_detail.html", context)


@require_GET
def person_detail(request, slug):
    """Страница человека: главное фото, биография, команды и фотографии.

    Фамилия несовершеннолетних не публикуется: заголовок, крошки и варианты
    имён строятся только из `public_name` и `is_full_name_public`.
    """
    person = get_visible_or_404(Person, request=request, slug=slug)
    # Хелпер отдаёт объект без предвыборки — перечитываем один раз: иначе
    # шаблон сделает отдельные запросы за главным фото, команды и варианты
    # имён. Порядок членств задан в `Prefetch`, а не в шаблоне: страница
    # печатает список как есть.
    person = (
        Person.public.select_related("avatar")
        .prefetch_related(
            Prefetch(
                "memberships",
                queryset=TeamMembership.objects.select_related("team").order_by(
                    F("year_from").desc(nulls_last=True), "team__name"
                ),
            ),
            "names",
        )
        .get(pk=person.pk)
    )

    # Карточка печатает основную команду и событие: без предвыборки каждая
    # карточка сделала бы свой запрос (подэтап 6.9 добавил команды в карточку).
    photos = with_people_flag(
        visible_photos().filter(photo_persons__person=person)
    ).select_related("team", "event")
    # Главное фото: аватар, если он видим; иначе — самое свежее видимое фото
    # с этим человеком. Невидимый аватар игнорируется: правило прав и статуса
    # живёт в `Photo.is_public`.
    hero_photo = None
    if person.avatar_id and person.avatar.is_public:
        hero_photo = person.avatar
    else:
        hero_photo = photos.order_by(*PHOTO_ORDERING).first()

    # Команда-черновик остаётся в списке: её название выводится текстом.
    memberships = person.memberships.all()
    # Позиции для шапки: уникальные непустые значения из членств.
    positions = list(
        dict.fromkeys(
            membership.position.strip()
            for membership in memberships
            if membership.position.strip()
        )
    )

    context = {
        "person": person,
        "hero_photo": hero_photo,
        "positions": positions,
        # Права и пропуски считаются здесь: вторая проверка в разметке
        # разошлась бы с сервисом, а гость увидел бы кнопку, которая
        # отвечает 404.
        "can_edit": can_edit_person(request.user, person),
        "can_contribute": can_contribute_person(request.user, person),
        "missing": person_missing_items(person),
        # Карьера: членства и факты со снимков в одной строке на команду.
        # В `bio` это не пишется — свободный текст принадлежит человеку,
        # а производное пересчитывается после каждого нового фото.
        "career_entries": career_entries(person),
        # Варианты имён скрываются здесь, а не в шаблоне: прозвище раскрыло бы
        # скрытую фамилию, и правило не должно зависеть от разметки.
        "name_variants": person.names.all() if person.is_full_name_public else [],
        "page_obj": paginate(
            request,
            photos.select_related("team", "event").order_by(*PHOTO_ORDERING),
            PHOTO_PAGE_SIZE,
        ),
        "attribute_items": attribute_items(person.attributes),
        # Заголовок и описание строятся только из `public_name`:
        # `display_name` содержит полную фамилию и в метатеги не попадает.
        # При скрытом имени именная фраза читалась бы как ошибка
        # («Человек Имя не указано…»), поэтому берём общее описание сайта.
        "meta": page_meta(
            request,
            title=person.public_name,
            description=(
                _("Человек %(name)s в архиве SportMemo.") % {"name": person.public_name}
                if person.is_full_name_public
                else ""
            ),
            image=hero_photo.preview if hero_photo else None,
            image_alt=person.public_name,
            noindex=not person.is_published,
        ),
        # `person_schema` сам возвращает `None` для скрытого имени:
        # правило живёт в сборке разметки, а не в представлении.
        "jsonld_blocks": compact(
            person_schema(request, person) if person.is_published else None
        ),
        "breadcrumbs": [
            {"url": reverse("core:home"), "label": _("Главная")},
            {"label": person.public_name},
        ],
        # Комментарии и ссылки обратной связи: цель одна на оба блока,
        # иначе жалоба ушла бы не к тому объекту, что обсуждают.
        **comments_context(request, person),
    }
    return render(request, "catalog/person_detail.html", context)


def _person_photo(request, person):
    """Снимок, с которого открыли страницу: `?photo=<pk>`.

    Год снимка подсказывает год членства, а его команды стоят первыми
    в подсказке формы. Чужой, черновой и не относящийся к человеку снимок
    игнорируется: подсказка не должна приходить из чужой карточки.
    """
    value = request.GET.get("photo") or request.POST.get("photo") or ""
    if not value.isdigit():
        return None
    return (
        visible_photos()
        .filter(pk=value, photo_persons__person=person)
        .select_related("team")
        .first()
    )


def _memberships_context(request, person, page_url):
    """Блок «Команды и роли»: список, форма и права на снятие.

    Один сборщик на обе страницы: правка и дополнение показывают один
    блок, и своя копия в каждой разошлась бы в правах. Шаблон печатает
    готовый набор номеров, а не решает, кому что положено.
    """
    memberships = list(
        person.memberships.select_related("team").order_by(
            F("year_from").desc(nulls_last=True), "team__name"
        )
    )
    photo = _person_photo(request, person)
    return {
        "memberships": memberships,
        "removable_membership_ids": {
            membership.pk
            for membership in memberships
            if can_remove_membership(request.user, person, membership)
        },
        "membership_form": PersonMembershipForm(
            person=person, user=request.user, photo=photo
        ),
        # Возврат ведёт к блоку, а не к началу страницы: блок стоит внизу,
        # и после добавления человек иначе не видит ни строки, ни сообщения.
        # `?photo=` сохраняется, чтобы год снимка остался подсказкой.
        "memberships_next_url": _block_url(page_url, photo, "person-teams"),
        "membership_photo": photo.pk if photo else "",
        # Подсказка честная: обычный вкладчик добавляет только команды
        # со снимков человека, и поле не должно обещать больше.
        "can_add_any_team": can_edit_person(request.user, person),
        "membership_limit_reached": membership_limit_reached(person),
    }


def _block_url(page_url, photo, anchor):
    """Адрес возврата к блоку страницы: `?photo=` и якорь.

    Якорь прокручивает страницу к блоку, который человек правил: без него
    добавленная команда появлялась за пределами экрана, и действие
    выглядело как «ничего не произошло».
    """
    url = f"{page_url}?photo={photo.pk}" if photo is not None else page_url
    return f"{url}#{anchor}"


def _person_return_page(request, person) -> str:
    """Какую страницу нарисовать после неудачной формы блока.

    `return_page` из формы — подсказка, а не право: вкладчику чужого
    опубликованного человека полная правка недоступна, и он получает
    страницу дополнения. Право проверяется заново, иначе подделанное
    поле открыло бы чужую форму сведений.
    """
    page = request.POST.get("return_page") or request.GET.get("return_page")
    if page == "edit" and can_edit_person(request.user, person):
        return "edit"
    if page == "contribute" and can_contribute_person(request.user, person):
        return "contribute"
    if can_edit_person(request.user, person):
        return "edit"
    return "contribute"


def _person_block_error(request, person, *, membership_form=None, names_form=None):
    """Страница-источник с ошибкой блока «Команды и роли» или имён, код 400.

    Ошибка показывается рядом с полем, а не сообщением наверху: блок стоит
    внизу страницы, и сообщение было вне экрана — действие выглядело как
    «ничего не произошло». Форма сведений собирается заново, чтобы страница
    осталась целой.
    """
    if _person_return_page(request, person) == "edit":
        context = _person_edit_context(
            request,
            person,
            PersonEditForm(
                instance=person,
                can_change_visibility=can_change_visibility(request.user, person),
            ),
        )
        template = "catalog/person_edit.html"
    else:
        context = _person_contribute_context(
            request, person, PersonContributeForm(person=person)
        )
        template = "catalog/person_contribute.html"
    if membership_form is not None:
        context["membership_form"] = membership_form
    if names_form is not None:
        context["names_form"] = names_form
    return render(request, template, context, status=400)


def _person_edit_context(request, person, form):
    """Контекст страницы правки человека.

    Одна сборка на GET и на неудачный POST: разойдись они, ошибка поля
    отдавалась бы сообщением, а форма теряла бы ввод.
    """
    edit_url = reverse("catalog:person_update", args=[person.slug])
    photo = _person_photo(request, person)
    return {
        "person": person,
        "form": form,
        # Варианты имён видны на правке и при скрытом имени: страницу
        # открывает автор или модератор, а им фамилия известна.
        "names": person.names.all(),
        "names_form": PersonNameForm(person=person),
        "names_next_url": _block_url(edit_url, photo, "person-names"),
        "names_photo": photo.pk if photo else "",
        # Кто видит страницу, тот и правит: право проверено до её сборки,
        # и вторая проверка в шаблоне разошлась бы с первой.
        "can_change_names": True,
        # Подсказка для возврата после неудачной формы блока: страницу
        # выбирает право, а не поле (`_person_return_page`).
        "return_page": "edit",
        **_memberships_context(request, person, edit_url),
        # Адрес возврата приходит из ссылки, по которой человек пришёл
        # (очередь модератора, страница человека). Без поля он вернулся бы
        # на карточку — это запасной вариант, а не единственный.
        "next_url": safe_next_url(request),
        "meta": page_meta(
            request,
            title=_("Редактирование сведений"),
            noindex=True,
            nofollow=True,
        ),
        "breadcrumbs": [
            {"url": reverse("core:home"), "label": _("Главная")},
            {"url": person.get_absolute_url(), "label": person.public_name},
            {"label": _("Редактирование")},
        ],
    }


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def person_update(request, slug):
    """Полная правка сведений о человеке.

    Правит автор и модератор (`get_editable_person_or_404`), посторонним —
    404, а не 403: не раскрываем существование чужого черновика. Статус
    публикации правка не сбрасывает — аудит ведёт история, а модератор
    проверяет карточку один раз; вернуть в очередь можно будет отдельным
    решением, если появится вандализм.

    `display_name` пересчитывает `Person.save()`: добавленная позже фамилия
    должна появиться на сайте без ручной правки админки.
    """
    person = get_editable_person_or_404(request, slug)
    # Право на видимость спрашиваем у правила, а не у роли: форму строит
    # тот же ответ, что и проверка в сервисе.
    can_change = can_change_visibility(request.user, person)

    if request.method == "POST":
        form = PersonEditForm(
            request.POST, instance=person, can_change_visibility=can_change
        )
        if form.is_valid():
            form.save()
            # Уточнение к сведениям решается самой правкой: замечание
            # не должно висеть в очереди после того, как данные исправлены.
            resolve_author_reports(person, request.user)
            messages.success(request, _("Изменения сохранены."))
            return redirect(safe_next(request, person.get_absolute_url()))
    else:
        form = PersonEditForm(instance=person, can_change_visibility=can_change)

    context = _person_edit_context(request, person, form)
    return render(request, "catalog/person_edit.html", context)


def _person_contribute_context(request, person, form):
    """Контекст страницы дополнения сведений о человеке.

    Одна сборка на GET и на неудачный POST: иначе ошибка поля отдавалась
    бы сообщением, а ввод терялся. Блок вариантов имён стоит здесь так же,
    как на полной правке: прозвище чаще знает не тот, кто завёл карточку.
    """
    contribute_url = reverse("catalog:person_contribute", args=[person.slug])
    photo = _person_photo(request, person)
    return {
        "person": person,
        "form": form,
        "names": person.names.all(),
        "names_form": PersonNameForm(person=person),
        "names_next_url": _block_url(contribute_url, photo, "person-names"),
        "names_photo": photo.pk if photo else "",
        # Право на страницу проверено до её сборки: кто её видит, тот и
        # добавляет вариант имени, и вторая проверка в шаблоне разошлась бы
        # с первой.
        "can_change_names": True,
        "return_page": "contribute",
        **_memberships_context(request, person, contribute_url),
        "meta": page_meta(
            request,
            title=_("Дополнение сведений"),
            noindex=True,
            nofollow=True,
        ),
        "breadcrumbs": [
            {"url": reverse("core:home"), "label": _("Главная")},
            {"url": person.get_absolute_url(), "label": person.public_name},
            {"label": _("Дополнение сведений")},
        ],
    }


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def person_contribute(request, slug):
    """Дополнить пустые сведения о человеке.

    Опубликованного человека дополняет любой вошедший, черновик — автор
    и модератор (`get_contributable_person_or_404`), посторонним — 404,
    а не 403: существование чужой карточки не раскрываем.

    Заполненное поле форма не показывает и не принимает, поэтому
    подделанный POST чужой вклад не перезапишет. Статус публикации
    дополнение не сбрасывает: это вклад, а не решение модератора.
    """
    person = get_contributable_person_or_404(request, slug)

    if request.method == "POST":
        form = PersonContributeForm(request.POST, person=person)
        if form.is_valid():
            # Человека могли дополнить, пока страница была открыта:
            # перечитываем его, иначе запись ушла бы поверх чужой правки.
            form.instance = get_contributable_person_or_404(request, slug)
            form.save()
            # Уточнение к сведениям закрывает сам вклад: замечание больше
            # не актуально, и в очереди ему делать нечего.
            resolve_author_reports(form.instance, request.user)
            if form.has_changes:
                messages.success(request, _("Спасибо! Сведения дополнены."))
            else:
                messages.info(request, _("Сведения уже дополнили. Спасибо!"))
            return redirect(person.get_absolute_url())
    else:
        form = PersonContributeForm(person=person)

    context = _person_contribute_context(request, person, form)
    return render(request, "catalog/person_contribute.html", context)


@post_action("core:home")
def person_name_add(request, slug):
    """Добавить вариант имени: вклад, а не полная правка.
    Правило то же, что у дополнения сведений (`can_contribute_person`):
    на опубликованного человека вариант добавляет любой вошедший, на
    черновик — автор и модератор. Прозвище или другое написание чаще знает
    не тот, кто завёл карточку.

    Пустое значение и повтор не пишутся: форма отвечает сообщением, а не
    отдельной страницей с ошибкой — блок стоит рядом с формой правки,
    и своя разметка дублировала бы всю страницу.

    Запасной адрес — главная: маршрут страницы человека требует аргумента,
    а `resolve_url` разворачивает имя без него. Скрытое поле `next` форма
    несёт всегда, поэтому до запаса дело доходит только при потере поля.
    """
    person = get_contributable_person_or_404(request, slug)
    form = PersonNameForm(request.POST, person=person)
    if not form.is_valid():
        return _person_block_error(request, person, names_form=form)

    name = form.save()
    if name is not None:
        messages.success(request, _("Вариант имени добавлен."))
    else:
        messages.info(request, _("Такой вариант имени уже есть."))
    return redirect(safe_next(request, person.get_absolute_url()))


@post_action("core:home")
def person_name_remove(request, slug, pk):
    """Снять вариант имени: только POST со страницы правки или дополнения.

    Право то же, что у добавления: вариант — вклад в карточку, и ошибочное
    написание исправляет любой вошедший, а не только автор. Кто и когда снял,
    остаётся в истории `PersonName`.

    Вариант ищется вместе с человеком, а не по одному номеру: номер
    угадывается по порядку, и по чужому можно было бы снять вариант
    с другого человека.
    """
    person = get_contributable_person_or_404(request, slug)
    name = person.names.filter(pk=pk).first()
    if name is not None:
        name.delete()
        messages.success(request, _("Вариант имени снят."))
    else:
        messages.info(request, _("Варианта имени уже нет."))
    return redirect(safe_next(request, person.get_absolute_url()))


@post_action("core:home")
def person_membership_add(request, slug):
    """Добавить человека в команду: вклад, а не полная правка.

    Команду, которая есть на снимке с человеком, добавляет любой вошедший
    (`can_add_membership`): снимок её подтверждает. Другую — только автор,
    модератор или доверенный. Отказ — сообщением, а не 404: страницу
    человек видит, и поле «Команда» в ней есть, прятать её незачем.

    Запасной адрес — главная: маршрут страницы человека требует аргумента,
    а `resolve_url` разворачивает имя без него. Скрытое поле `next` форма
    несёт всегда, поэтому до запаса дело доходит только при потере поля.
    """
    person = get_contributable_person_or_404(request, slug)
    photo = _person_photo(request, person)
    form = PersonMembershipForm(
        request.POST, person=person, user=request.user, photo=photo
    )
    back = safe_next(request, person.get_absolute_url())

    if not form.is_valid():
        return _person_block_error(request, person, membership_form=form)

    if not can_add_membership(
        request.user, person, form.cleaned_data.get("team"), photo
    ):
        messages.error(
            request,
            _("Эту команду может указать только автор карточки или модератор."),
        )
        return redirect(back)

    membership = form.save()
    if membership is None:
        messages.info(request, _("Такая команда уже указана."))
    else:
        messages.success(request, _("Команда добавлена."))
    return redirect(back)


@post_action("core:home")
def person_membership_remove(request, slug, pk):
    """Снять членство: только POST со страницы правки или дополнения.

    Членство ищется вместе с человеком, а не по одному номеру: номер
    угадывается по порядку, и по чужому можно было бы снять команду
    с другого человека. Отказ — сообщением: страница открыта, а строка
    списка не должна пропадать молча.
    """
    person = get_contributable_person_or_404(request, slug)
    back = safe_next(request, person.get_absolute_url())
    membership = person.memberships.filter(pk=pk).first()
    if membership is None:
        messages.info(request, _("Такой команды уже нет."))
        return redirect(back)
    if not can_remove_membership(request.user, person, membership):
        messages.error(
            request,
            _("Снять команду может автор карточки, модератор или тот, кто её указал."),
        )
        return redirect(back)

    remove_membership(person, membership)
    messages.success(request, _("Команда снята."))
    return redirect(back)


@post_action("core:home")
def person_avatar_set(request, slug, pk):
    """Сделать снимок главным фото человека: только POST с блока людей.

    Главное фото — витрина карточки, и ставит его автор, модератор или
    доверенный (`can_set_avatar`): витрину не должен переставлять случайный
    вкладчик. Снимок берётся из `Photo.public`: удалённое и слитое фото
    в витрину не попадает. Человек обязан быть на снимке отмечен — иначе
    карточка показывала бы чужое лицо.

    Непубличное фото разрешено: автор ставит главным свой черновик, а
    страница сама откатывается на первое видимое фото, пока снимок
    не опубликован (`Photo.is_public`).
    """
    person = get_avatar_person_or_404(request, slug)
    back = safe_next(request, person.get_absolute_url())
    try:
        photo = Photo.public.get(pk=pk)
    except Photo.DoesNotExist:
        messages.error(request, _("Фотография не найдена."))
        return redirect(back)

    if not photo.photo_persons.filter(person=person).exists():
        messages.error(request, _("Человек не отмечен на этой фотографии."))
        return redirect(back)

    if person.avatar_id == photo.pk:
        messages.info(request, _("Это фото уже главное."))
        return redirect(back)

    person.avatar = photo
    person.save(update_fields=["avatar", "updated_at"])
    messages.success(request, _("Фото стало главным."))
    return redirect(back)


@login_required
@require_http_methods(["GET", "POST"])
def team_create(request):
    """Создание команды: статус решает правило модерации.

    Обычный автор получает черновик и ждёт модератора, доверенный публикует
    сразу (`initial_status_for`). Вид спорта берётся из `default_sport()`:
    выбора в интерфейсе нет, схема мультиспортная (инвариант № 1). Активных
    видов спорта нет — форма недоступна: показать сообщение честнее, чем
    падать на пустом `sport`.
    """
    sport = default_sport()
    # Адрес возврата нужен форме фото: человек заводит команду прямо
    # из формы загрузки и должен вернуться туда же, а не на визитку.
    next_url = safe_next_url(request)

    if request.method == "POST" and sport is not None:
        form = TeamForm(request.POST, request.FILES, sport=sport)
        if form.is_valid():
            team = form.save(commit=False)
            team.sport = sport
            team.status = initial_status_for(request.user)
            team.created_by = request.user
            team.save()
            # Склонение у каждой модели своё, поэтому сообщение живёт
            # в представлении, а не в общей функции правила статуса.
            if team.is_published:
                messages.success(request, _("Команда создана и опубликована."))
            else:
                messages.success(
                    request,
                    _("Команда создана и отправлена на проверку модератору."),
                )
            if next_url:
                return redirect(next_with_team(next_url, team))
            return redirect(team.get_absolute_url())
    elif sport is not None:
        form = TeamForm(sport=sport, initial={"name": initial_name(request)})
    else:
        form = None

    context = {
        "form": form,
        "team": None,
        "next_url": next_url,
        "form_action": reverse("catalog:team_create"),
        "form_title": _("Новая команда"),
        "submit_label": _("Создать"),
        "sport": sport,
        "meta": page_meta(
            request,
            title=_("Новая команда"),
            noindex=True,
            nofollow=True,
        ),
        "breadcrumbs": [
            {"url": reverse("core:home"), "label": _("Главная")},
            {"url": reverse("catalog:team_list"), "label": _("Команды")},
            {"label": _("Новая команда")},
        ],
    }
    return render(request, "catalog/team_form.html", context)


@login_required
@require_http_methods(["GET", "POST"])
def team_update(request, slug):
    """Правка своей команды.

    Опубликованная команда остаётся опубликованной: правки автора не должны
    ждать модератора, а изменение всё равно попадает в историю. Вернуться
    к повторной модерации можно, если появится вандализм.
    """
    team = get_editable_or_404(request, Team, slug, "Команда не найдена")

    if request.method == "POST":
        form = TeamForm(request.POST, request.FILES, instance=team, sport=team.sport)
        if form.is_valid():
            form.save()
            # Уточнение к сведениям решается правкой: иначе оно осталось бы
            # висеть в очереди после исправления.
            resolve_author_reports(team, request.user)
            messages.success(request, _("Изменения сохранены."))
            return redirect(team.get_absolute_url())
    else:
        form = TeamForm(instance=team, sport=team.sport)

    context = {
        "form": form,
        "team": team,
        "form_action": reverse("catalog:team_update", args=[team.slug]),
        "form_title": _("Редактирование команды"),
        "submit_label": _("Сохранить"),
        "sport": team.sport,
        "meta": page_meta(
            request,
            title=_("Редактирование команды"),
            noindex=True,
            nofollow=True,
        ),
        "breadcrumbs": [
            {"url": reverse("core:home"), "label": _("Главная")},
            {"url": reverse("catalog:team_list"), "label": _("Команды")},
            {"url": team.get_absolute_url(), "label": team.name},
            {"label": _("Редактирование")},
        ],
    }
    return render(request, "catalog/team_form.html", context)


@login_required
@require_GET
def my_teams(request):
    """Свои команды: любые статусы, включая мягко удалённые.

    Менеджер по умолчанию, а не `public`: автор должен видеть и то, что
    модератор убрал, — иначе команда исчезнет без объяснения.
    """
    teams = (
        Team.objects.filter(created_by=request.user)
        .select_related("sport")
        .order_by("-created_at")
    )
    context = {
        "teams": teams,
        "meta": page_meta(
            request,
            title=_("Мои команды"),
            noindex=True,
            nofollow=True,
        ),
        "breadcrumbs": [
            {"url": reverse("core:home"), "label": _("Главная")},
            {"label": _("Мои команды")},
        ],
    }
    return render(request, "catalog/my_teams.html", context)


@login_required
@require_http_methods(["GET", "POST"])
def event_create(request):
    """Создание события: статус решает правило модерации.

    Обычный автор получает черновик и ждёт модератора, доверенный публикует
    сразу (`initial_status_for`). Вид спорта берётся из `default_sport()`:
    выбора в интерфейсе нет, схема мультиспортная (инвариант № 1). Активных
    видов спорта нет — форма недоступна: показать сообщение честнее, чем
    падать на пустом `sport`.

    Событие заводят прямо из формы загрузки фото — там же, где команду:
    поле «Событие» требует существующей записи, и без этой формы человек
    не мог бы её создать.
    """
    sport = default_sport()
    next_url = safe_next_url(request)

    if request.method == "POST" and sport is not None:
        form = EventForm(request.POST, sport=sport)
        if form.is_valid():
            event = form.save(commit=False)
            event.sport = sport
            event.status = initial_status_for(request.user)
            event.created_by = request.user
            event.save()
            if event.is_published:
                messages.success(request, _("Событие создано и опубликовано."))
            else:
                messages.success(
                    request,
                    _("Событие создано и отправлено на проверку модератору."),
                )
            if next_url:
                return redirect(next_with_param(next_url, "event", event.pk))
            return redirect(event.get_absolute_url())
    elif sport is not None:
        form = EventForm(sport=sport, initial={"name": initial_name(request)})
    else:
        form = None

    context = {
        "form": form,
        "event": None,
        "next_url": next_url,
        "form_action": reverse("catalog:event_create"),
        "form_title": _("Новое событие"),
        "submit_label": _("Создать"),
        "sport": sport,
        "meta": page_meta(
            request,
            title=_("Новое событие"),
            noindex=True,
            nofollow=True,
        ),
        "breadcrumbs": [
            {"url": reverse("core:home"), "label": _("Главная")},
            {"url": reverse("catalog:event_list"), "label": _("События")},
            {"label": _("Новое событие")},
        ],
    }
    return render(request, "catalog/event_form.html", context)


@login_required
@require_http_methods(["GET", "POST"])
def event_update(request, slug):
    """Правка своего события.

    Опубликованное событие остаётся опубликованным — то же правило, что
    у команды: правки автора не должны ждать модератора, а изменение всё
    равно попадает в историю.
    """
    event = get_editable_or_404(request, Event, slug, "Событие не найдено")

    if request.method == "POST":
        form = EventForm(request.POST, instance=event, sport=event.sport)
        if form.is_valid():
            form.save()
            resolve_author_reports(event, request.user)
            messages.success(request, _("Изменения сохранены."))
            return redirect(event.get_absolute_url())
    else:
        form = EventForm(instance=event, sport=event.sport)

    context = {
        "form": form,
        "event": event,
        "form_action": reverse("catalog:event_update", args=[event.slug]),
        "form_title": _("Редактирование события"),
        "submit_label": _("Сохранить"),
        "sport": event.sport,
        "meta": page_meta(
            request,
            title=_("Редактирование события"),
            noindex=True,
            nofollow=True,
        ),
        "breadcrumbs": [
            {"url": reverse("core:home"), "label": _("Главная")},
            {"url": reverse("catalog:event_list"), "label": _("События")},
            {"url": event.get_absolute_url(), "label": event.name},
            {"label": _("Редактирование")},
        ],
    }
    return render(request, "catalog/event_form.html", context)


@login_required
@require_GET
def my_events(request):
    """Свои события: любые статусы, включая мягко удалённые."""
    events = (
        Event.objects.filter(created_by=request.user)
        .select_related("sport")
        .order_by("-created_at")
    )
    context = {
        "events": events,
        "meta": page_meta(
            request,
            title=_("Мои события"),
            noindex=True,
            nofollow=True,
        ),
        "breadcrumbs": [
            {"url": reverse("core:home"), "label": _("Главная")},
            {"label": _("Мои события")},
        ],
    }
    return render(request, "catalog/my_events.html", context)
