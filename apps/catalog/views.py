"""Представления публичного каталога.

Списки и страницы команд, событий и людей, а также создание и правка команды
зарегистрированным пользователем.
"""

import json
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import F, Prefetch, Q
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext_lazy as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods

from apps.catalog.avatars import (
    reset_avatar_crop,
    save_avatar_crop,
    set_avatar_photo,
)
from apps.catalog.filters import event_filters, person_filters, team_filters
from apps.catalog.forms import EventForm, TeamForm
from apps.catalog.models import Event, Person, Team, TeamMembership
from apps.catalog.person_forms import (
    AvatarCropForm,
    PersonContributeForm,
    PersonCreateForm,
    PersonEditForm,
    PersonNamesForm,
    TeamMembershipFormSet,
)
from apps.catalog.person_hero import hero_photo as pick_hero_photo
from apps.catalog.person_list import PERSON_PAGE_SIZE, card_images
from apps.catalog.person_rules import (
    can_change_visibility,
    can_contribute_person,
    can_edit_person,
    can_set_avatar,
    filled_items,
    get_avatar_person_or_404,
    get_contributable_person_or_404,
    is_person_owner,
    person_missing_items,
)
from apps.catalog.person_teams import (
    career_entries,
    membership_limit_reached,
    membership_team_options,
    membership_team_queryset,
    person_positions,
    photo_career_facts,
)
from apps.catalog.roster import (
    memberships_in_year,
    roster_years,
    team_fallback_year,
)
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
from apps.moderation import claims
from apps.moderation import users as moderation_users
from apps.moderation.forms import ClaimForm
from apps.moderation.reports import resolve_author_reports
from apps.moderation.services import initial_status_for
from apps.photos import contributions, people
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
    team = Team.public.select_related("sport", "created_by").get(pk=team.pk)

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
    fallback_year = team_fallback_year(team)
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
        "author_account_url": moderation_users.moderator_account_url(
            request, team.created_by
        ),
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
    event = Event.public.select_related("sport", "created_by").get(pk=event.pk)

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
        "author_account_url": moderation_users.moderator_account_url(
            request, event.created_by
        ),
        "breadcrumbs": [
            {"url": reverse("core:home"), "label": _("Главная")},
            {"url": reverse("catalog:event_list"), "label": _("События")},
            {"label": event.name},
        ],
        **comments_context(request, event),
    }
    return render(request, "catalog/event_detail.html", context)


@require_GET
def person_list(request):
    """Список опубликованных людей с поиском, фильтрами и сортировкой.

    Отбор и порядок разбирает `apps/catalog/filters.py`: там же живут
    справочники вариантов и нормализованный запрос для `canonical`.
    При поисковом запросе страница закрыта от индексации и не выводит
    `canonical`: адреса с произвольным запросом поисковику не нужны.
    """
    filters = person_filters(request)
    has_query = bool(filters.panel.search.value)
    page_obj = paginate(
        request, filters.queryset.select_related("avatar"), PERSON_PAGE_SIZE
    )
    # Картинку карточки собирает `card_images()` пачкой: шаблон печатает
    # готовый адрес и не ходит за фото сам.
    images = card_images(page_obj.object_list)
    for person in page_obj.object_list:
        person.image_url = images.get(person.pk, "")
    context = {
        "page_obj": page_obj,
        "filters": filters.panel,
        "meta": page_meta(
            request,
            title=_("Люди"),
            description=_(
                "Люди в архиве SportMemo: игроки, тренеры и участники команд."
            ),
            noindex=has_query,
            include_canonical=not has_query,
            canonical_query=filters.query,
        ),
        "breadcrumbs": [
            {"url": reverse("core:home"), "label": _("Главная")},
            {"label": _("Люди")},
        ],
    }
    return render(request, "catalog/person_list.html", context)


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def person_create(request):
    """Завести человека из списка людей, без снимка.

    Форма та же, что на фото, только без роли и позиции: отмечать человека
    не на чем. Политика и сервис общие, поэтому статус и видимость имени
    не расходятся с созданием на снимке (инвариант № 8).

    Суточный предел проверяется после формы: невалидный ввод должен
    показать свою ошибку, а не «лимит исчерпан».
    """
    if request.method == "POST":
        form = PersonCreateForm(request.POST, user=request.user)
        if form.is_valid():
            if contributions.person_creation_limit_reached(request.user):
                messages.error(
                    request,
                    _(
                        "За сутки можно завести не больше %(limit)s человек. "
                        "Попробуйте позже."
                    )
                    % {"limit": contributions.DAILY_PEOPLE_LIMIT},
                )
                return redirect("catalog:person_list")
            person = people.create_person(
                form.save(commit=False),
                user=request.user,
                alias=form.cleaned_data["alias"],
            )
            if person.is_published:
                messages.success(request, _("Человек создан и опубликован."))
            else:
                messages.success(
                    request,
                    _("Человек создан и отправлен на проверку модератору."),
                )
            # Кнопка «Это я»: карточка заведена, теперь открываем страницу
            # подтверждения заявки. Право проверяется заново — подделанный
            # POST не откроет заявку тому, кому нельзя.
            if request.POST.get("claim_self") and claims.is_claimable(
                request.user, person
            ):
                return redirect(reverse("catalog:person_claim", args=[person.slug]))
            return redirect(person.get_absolute_url())
    else:
        form = PersonCreateForm(user=request.user)

    context = {
        "form": form,
        "duplicates": form.duplicates,
        "policy": form.policy,
        # Кнопка «Это я»: завести человека и сразу открыть заявку.
        "can_claim_self": claims.can_claim_new_person(request.user),
        "meta": page_meta(
            request,
            title=_("Новый человек"),
            noindex=True,
            nofollow=True,
        ),
        "breadcrumbs": [
            {"url": reverse("core:home"), "label": _("Главная")},
            {"url": reverse("catalog:person_list"), "label": _("Люди")},
            {"label": _("Новый человек")},
        ],
    }
    return render(request, "catalog/person_form.html", context)


def _hero_image_url(person, hero_photo):
    """Картинка витрины: превью рамки, иначе превью главного фото.

    Превью показывается только при видимом `avatar`: черновик аватара
    в публичную разметку не попадает, и страница откатывается на
    fallback-снимок, который шаблон и так видит.
    """
    if person.avatar_id and person.avatar.is_public and person.avatar_preview:
        return person.avatar_preview.url
    if hero_photo is not None:
        return hero_photo.thumbnail.url
    return ""


def _hero_meta_image(person, hero_photo):
    """Картинка `og:image`: та же витрина, но в разрешении для соцсетей."""
    if person.avatar_id and person.avatar.is_public and person.avatar_preview:
        return person.avatar_preview
    return hero_photo.preview if hero_photo else None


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
        Person.public.select_related("avatar", "created_by", "user")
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
    # Правило выбора главного фото живёт в `person_hero`: страница человека,
    # заявка и страница рамки должны показывать один и тот же снимок.
    hero_photo = pick_hero_photo(person, photos)

    # Команда-черновик остаётся в списке: её название выводится текстом.
    memberships = person.memberships.all()
    # Позиции для шапки: нормализованные и без дублей, правило живёт
    # в `person_positions()`.
    positions = person_positions(memberships)

    context = {
        "person": person,
        "hero_photo": hero_photo,
        "hero_image_url": _hero_image_url(person, hero_photo),
        "positions": positions,
        # Права и пропуски считаются здесь: вторая проверка в разметке
        # разошлась бы с сервисом, а гость увидел бы кнопку, которая
        # отвечает 404.
        "can_edit": can_edit_person(request.user, person),
        # Кнопка «Изменить главное фото»: право на витрину и наличие снимка,
        # на котором можно поставить рамку.
        "can_set_avatar": can_set_avatar(request.user, person),
        "has_hero_photo": hero_photo is not None,
        "author_account_url": moderation_users.moderator_account_url(
            request, person.created_by
        ),
        "can_contribute": can_contribute_person(request.user, person),
        # Кнопка «Это я» и метка владельца считаются правилами заявки,
        # а не шаблоном: вторая проверка в разметке разошлась бы с POST.
        "claim_state": claims.claim_state_for(request.user, person),
        "owner_label": claims.owner_label(request.user, person),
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
            image=_hero_meta_image(person, hero_photo),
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


def _person_team(request, person, photo):
    """Команда из `?team=<pk>`: возврат после её создания.

    Ссылка «Создать команду» возвращает на правку с номером новой команды,
    и первая пустая строка карьеры сразу её подставляет. Недоступная
    команда игнорируется: id в адресе — подсказка, а не право.
    """
    value = request.GET.get("team") or ""
    if not value.isdigit():
        return None
    return (
        membership_team_queryset(request.user, person, photo).filter(pk=value).first()
    )


def _error_summary(form, formset, names_form):
    """Короткая сводка ошибок для верха страницы.

    Подписи полей и строк собирает представление: шаблон не знает,
    какое поле у какой формы и что строка формсета — карьера.
    """
    items = []
    for error in form.non_field_errors():
        items.append(str(error))
    for name, field in form.fields.items():
        for error in form.errors.get(name, []):
            items.append(f"{field.label}: {error}")
    for error in names_form.non_field_errors():
        items.append(str(error))
    for name, field in names_form.fields.items():
        for error in names_form.errors.get(name, []):
            items.append(f"{field.label}: {error}")
    for error in formset.non_form_errors():
        items.append(str(error))
    for index, row in enumerate(formset.forms, start=1):
        prefix = _("Карьера, строка %(row)s") % {"row": index}
        for error in row.non_field_errors():
            items.append(f"{prefix}: {error}")
        for name, field in row.fields.items():
            for error in row.errors.get(name, []):
                items.append(f"{prefix}: {field.label}: {error}")
    return items


def _person_edit_context(
    request, person, *, form, formset, names_form, photo, show_errors=True
):
    """Контекст единой страницы правки и дополнения человека.

    Одна сборка на GET и на неудачный POST: разойдись они, ошибка поля
    отдавалась бы сообщением, а форма теряла бы ввод. `show_errors=False`
    нужен кнопке «Добавить команду» без JavaScript: она добавляет строку,
    а не проверяет форму.
    """
    can_edit = can_edit_person(request.user, person)
    if can_edit:
        readonly_memberships = []
    else:
        removable_ids = set(formset.get_queryset().values_list("pk", flat=True))
        readonly_memberships = [
            membership
            for membership in person.memberships.select_related("team").order_by(
                F("year_from").desc(nulls_last=True), "team__name"
            )
            if membership.pk not in removable_ids
        ]
    return {
        "person": person,
        "form": form,
        "formset": formset,
        "names_form": names_form,
        "can_edit": can_edit,
        "can_change_visibility": can_change_visibility(request.user, person),
        "is_owner": is_person_owner(request.user, person),
        "can_remove_names": names_form.can_remove,
        # Заполненное вкладчик видит списком, а не полями: изменить его
        # он не вправе.
        "filled_items": [] if can_edit else filled_items(person),
        "readonly_memberships": readonly_memberships,
        # Команды со снимков, которых нет в членствах: публичная «Карьера»
        # их показывает, и форма должна объяснить, откуда строка.
        "photo_career": photo_career_facts(person),
        "team_options": [
            team.full_name
            for team in membership_team_options(request.user, person, photo)
        ],
        "membership_limit_reached": membership_limit_reached(person),
        "photo": photo.pk if photo else "",
        "next_url": safe_next_url(request),
        "error_summary": (
            _error_summary(form, formset, names_form) if show_errors else []
        ),
        "meta": page_meta(
            request,
            title=(
                _("Редактирование сведений") if can_edit else _("Дополнение сведений")
            ),
            noindex=True,
            nofollow=True,
        ),
        "breadcrumbs": [
            {"url": reverse("core:home"), "label": _("Главная")},
            {"url": person.get_absolute_url(), "label": person.public_name},
            {"label": (_("Редактирование") if can_edit else _("Дополнение сведений"))},
        ],
    }


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def person_update(request, slug):
    """Единая страница правки и дополнения карточки человека.

    Один URL открывается вкладчику, владельцу, автору, модератору
    и доверенному; набор полей и прав решает роль. Один POST сохраняет
    основное, карьеру, варианты имени и биографию, и ошибка в любой части
    не записывает остальные: иначе карточка осталась бы наполовину
    сохранённой.

    Доступ проверяет `get_contributable_person_or_404`: опубликованного
    человека открывает любой вошедший, черновик — только автор, модератор
    и владелец; посторонним — 404, а не 403.
    """
    person = get_contributable_person_or_404(request, slug)
    can_edit = can_edit_person(request.user, person)
    is_owner = is_person_owner(request.user, person)
    can_change = can_change_visibility(request.user, person)
    photo = _person_photo(request, person)
    edit_url = reverse("catalog:person_update", args=[person.slug])
    page_url = f"{edit_url}?photo={photo.pk}" if photo else edit_url

    if request.method == "POST":
        # Кнопка «Добавить команду» без JavaScript отправляет форму:
        # добавляем строку на сервере и возвращаем страницу с введёнными
        # значениями, не проверяя форму.
        add_row = "add_membership_row" in request.POST
        data = request.POST
        if add_row:
            data = request.POST.copy()
            total = int(data.get("memberships-TOTAL_FORMS", 0)) + 1
            data["memberships-TOTAL_FORMS"] = str(total)
        if can_edit:
            form = PersonEditForm(
                data,
                instance=person,
                can_change_visibility=can_change,
                is_owner=is_owner,
            )
        else:
            form = PersonContributeForm(data, person=person)
        formset = TeamMembershipFormSet(
            data,
            instance=person,
            user=request.user,
            photo=photo,
            page_url=page_url,
        )
        names_form = PersonNamesForm(data, person=person, user=request.user)
        if add_row:
            context = _person_edit_context(
                request,
                person,
                form=form,
                formset=formset,
                names_form=names_form,
                photo=photo,
                show_errors=False,
            )
            return render(request, "catalog/person_edit.html", context)
        # Все части проверяются до сохранения: ошибка в одной не должна
        # оставить наполовину записанную карточку.
        form_valid = form.is_valid()
        formset_valid = formset.is_valid()
        names_valid = names_form.is_valid()
        if form_valid and formset_valid and names_valid:
            with transaction.atomic():
                if not can_edit:
                    # Человека могли дополнить, пока страница была открыта:
                    # перечитываем, иначе запись ушла бы поверх чужой правки.
                    form.instance = get_contributable_person_or_404(request, slug)
                form.save()
                added, updated, removed = formset.save()
                names_form.save()
                # Уточнение к сведениям закрывает сама правка: замечание
                # не должно висеть в очереди после того, как данные исправлены.
                resolve_author_reports(form.instance, request.user)
            if can_edit:
                messages.success(request, _("Изменения сохранены."))
            elif (
                form.has_changes
                or added
                or updated
                or removed
                or names_form.has_changes
            ):
                messages.success(request, _("Спасибо! Сведения дополнены."))
            else:
                messages.info(request, _("Сведения уже дополнили. Спасибо!"))
            return redirect(safe_next(request, person.get_absolute_url()))
        context = _person_edit_context(
            request,
            person,
            form=form,
            formset=formset,
            names_form=names_form,
            photo=photo,
        )
        return render(request, "catalog/person_edit.html", context, status=400)

    if can_edit:
        form = PersonEditForm(
            instance=person,
            can_change_visibility=can_change,
            is_owner=is_owner,
        )
    else:
        form = PersonContributeForm(person=person)
    team = _person_team(request, person, photo)
    formset = TeamMembershipFormSet(
        instance=person,
        user=request.user,
        photo=photo,
        page_url=page_url,
        extra_rows=1 if team else 0,
        initial=[{"team_name": team.full_name, "team_id": team.pk}] if team else None,
    )
    names_form = PersonNamesForm(person=person, user=request.user)
    context = _person_edit_context(
        request,
        person,
        form=form,
        formset=formset,
        names_form=names_form,
        photo=photo,
    )
    return render(request, "catalog/person_edit.html", context)


@login_required
@require_GET
def person_contribute(request, slug):
    """Старый адрес дополнения: редирект на единую страницу правки.

    Ссылки из писем и закладки должны продолжать работать, а query
    (`?photo=`, `?next=`) — сохраняться: по ним открывается тот же снимок
    и возврат.
    """
    url = reverse("catalog:person_update", args=[slug])
    query = request.GET.urlencode()
    if query:
        url = f"{url}?{query}"
    return redirect(url)


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def person_claim(request, slug):
    """Страница подтверждения заявки «Это я».

    GET показывает объяснение и форму, POST отправляет заявку. Отдельная
    страница нужна, чтобы случайный клик не создавал заявку: человек
    читает, что произойдёт, и сам рассказывает о себе. Право подать
    проверяет `claim_state_for()` — вторая проверка в шаблоне разошлась бы
    с POST. Объект берётся через `get_visible_or_404`: постороннему
    черновик — 404, а заявка на скрытую карточку обошла бы решение
    модератора.
    """
    person = get_visible_or_404(Person, request=request, slug=slug)
    state = claims.claim_state_for(request.user, person)
    if state.key == claims.STATE_PENDING:
        messages.info(request, _("Заявка уже на рассмотрении."))
        return redirect(person.get_absolute_url())
    if not state.can_submit:
        messages.error(request, _("Эту карточку сейчас нельзя заявить."))
        return redirect(person.get_absolute_url())

    if request.method == "POST":
        form = ClaimForm(request.POST)
        if form.is_valid():
            claim = claims.submit_claim(
                request.user, person, form.cleaned_data["message"]
            )
            if claim is None:
                messages.error(request, _("Эту карточку сейчас нельзя заявить."))
            else:
                messages.success(
                    request,
                    _(
                        "Заявка отправлена. Модератор проверит её и может "
                        "написать вам на почту."
                    ),
                )
            return redirect(safe_next(request, person.get_absolute_url()))
        status = 400
    else:
        form = ClaimForm()
        status = 200

    person = Person.public.select_related("avatar").get(pk=person.pk)
    photos = visible_photos().filter(photo_persons__person=person)
    hero_photo = pick_hero_photo(person, photos)
    first_membership = person.memberships.select_related("team").order_by("pk").first()
    context = {
        "person": person,
        "form": form,
        "state": state,
        "draft_notice": claims.claim_page_note(person),
        "hero_photo": hero_photo,
        "hero_image_url": _hero_image_url(person, hero_photo),
        "first_membership": first_membership,
        "next_url": person.get_absolute_url(),
        "meta": page_meta(
            request,
            title=_("Заявка «Это я»"),
            description="",
            noindex=True,
            nofollow=True,
        ),
        "breadcrumbs": [
            {"url": reverse("core:home"), "label": _("Главная")},
            {"url": person.get_absolute_url(), "label": person.public_name},
            {
                "label": _("Заявка «Это я»"),
            },
        ],
    }
    return render(request, "catalog/person_claim.html", context, status=status)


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

    set_avatar_photo(person, photo)
    messages.success(request, _("Фото стало главным."))
    return redirect(back)


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def person_avatar_crop(request, slug):
    """Рамка портрета для витрины карточки человека.

    Источник — `display` показанного фото: оригинал не отдаётся никому,
    а витрина и так строится от `display`. Если главное фото ещё не выбрано
    явно, показывается fallback-снимок, и сохранение рамки закрепляет его
    как `avatar` (`save_avatar_crop`): иначе рамка описывала бы снимок,
    которого в витрине нет.

    Право проверяет `get_avatar_person_or_404`: посторонним — 404,
    а не 403, как у остальных правок. Нет видимого фото — рамку ставить
    не на что, отвечаем 404.
    """
    person = get_avatar_person_or_404(request, slug)
    photos = visible_photos().filter(photo_persons__person=person)
    photo = pick_hero_photo(person, photos)
    if photo is None:
        raise Http404("У человека нет фотографий")
    is_fallback = not (person.avatar_id and person.avatar.is_public)
    photo_options = [
        {
            "photo": item,
            "is_current": item.pk == photo.pk,
            "caption": item.display_caption or f"Фото #{item.pk}",
        }
        for item in photos.order_by(*PHOTO_ORDERING)
    ]

    if request.method == "POST":
        form = AvatarCropForm(request.POST)
        if form.is_valid():
            if form.cleaned_data["action"] == AvatarCropForm.ACTION_RESET:
                reset_avatar_crop(person)
                messages.success(request, _("Рамка сброшена."))
            else:
                save_avatar_crop(person, photo, form.cleaned_data["crop_data"])
                messages.success(request, _("Рамка сохранена."))
            return redirect(person.get_absolute_url())
        status = 400
    else:
        form = AvatarCropForm()
        status = 200

    context = {
        "person": person,
        "photo": photo,
        "form": form,
        "is_fallback": is_fallback,
        # Текущую рамку кропер получает готовым JSON: шаблон не собирает
        # словарь и не решает, что показать.
        "current_crop": json.dumps(person.avatar_crop) if person.avatar_crop else "",
        "photo_options": photo_options,
        "avatar_page_url": request.get_full_path(),
        "meta": page_meta(
            request,
            title=_("Главное фото"),
            description="",
            noindex=True,
            nofollow=True,
        ),
        "breadcrumbs": [
            {"url": reverse("core:home"), "label": _("Главная")},
            {"url": person.get_absolute_url(), "label": person.public_name},
            {"label": _("Главное фото")},
        ],
    }
    return render(request, "catalog/person_avatar_crop.html", context, status=status)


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
