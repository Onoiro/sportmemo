"""Служебные представления приложения core."""

from django.conf import settings
from django.contrib.sites.shortcuts import get_current_site
from django.db import connection
from django.db.models import Count, F
from django.http import Http404, JsonResponse, QueryDict
from django.shortcuts import render
from django.urls import reverse
from django.utils.translation import gettext_lazy as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from apps.core.schema import compact, website_schema
from apps.core.seo import HOME_OG_IMAGE, SITE_NAME, page_meta
from apps.core.shortcuts import (
    PHOTO_ORDERING,
    PHOTO_PAGE_SIZE,
    archive_stats,
    paginate,
    photos_count,
    visible_photos,
    with_people_flag,
)

# Порция галереи главной: общая с htmx-фрагментом и страницами списков.
# Отдельное число подмешало бы фото, которых на странице не было.
HOME_PHOTO_LIMIT = PHOTO_PAGE_SIZE
# Размер порции галереи года: общий с htmx-фрагментом, иначе «показать ещё»
# подмешает фото, которых на странице не было.
YEAR_PHOTO_LIMIT = PHOTO_PAGE_SIZE


@require_GET
@never_cache
def healthz(request):
    """Проверка работоспособности: приложение и соединение с БД."""
    checks = {"app": "ok"}
    status = 200

    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
        checks["db"] = "ok"
    except Exception as exc:  # noqa: BLE001 — healthcheck не должен падать
        checks["db"] = f"error: {exc.__class__.__name__}"
        status = 503

    return JsonResponse(checks, status=status)


@require_GET
def robots_txt(request):
    """`robots.txt` отдаёт Django, а не nginx.

    Так адрес карты сайта и список закрытых разделов лежат рядом с кодом
    и попадают в репозиторий. Домен берётся из `django.contrib.sites`,
    а не из `request.get_host()`: за сайтом стоит nginx, и адрес зависел бы
    от настроек прокси, а не от проекта.

    Это вежливая просьба, а не защита: страницу можно открыть по прямой
    ссылке. Черновики защищает `get_visible_or_404`.

    При `SPORTMEMO_NOINDEX_ALL` (стейдж) отдаётся один `Disallow: /`
    без карты сайта: карта стейджа поисковику не нужна и вредна.
    """
    site = get_current_site(request)
    sitemap_url = (
        f"{request.scheme}://{site.domain}"
        f"{reverse('django.contrib.sitemaps.views.index')}"
    )
    return render(
        request,
        "robots.txt",
        {
            "sitemap_url": sitemap_url,
            "disallow_all": settings.SPORTMEMO_NOINDEX_ALL,
        },
        content_type="text/plain",
    )


@require_GET
def home(request):
    """Главная страница: поиск, статистика и последние фото.

    Порция последних фото пагинируется тем же правилом, что и остальные
    галереи: «показать ещё» ведёт на общий htmx-фрагмент, и порядок
    с размером порции обязаны совпадать, иначе вторая порция подмешает
    фото, которых на странице не было.
    """
    latest = (
        with_people_flag(visible_photos())
        .select_related("team", "event")
        .order_by(*PHOTO_ORDERING)
    )
    page_obj = paginate(request, latest, HOME_PHOTO_LIMIT)
    context = {
        "stats": archive_stats(),
        "latest_photos": page_obj.object_list,
        "page_obj": page_obj,
        # Имя сайта на главной стоит первым, а не суффиксом: «SportMemo —
        # архив спортивных фотографий» читается как название, а не как
        # страница сайта SportMemo. Описание берётся общее, из `page_meta`.
        "meta": page_meta(
            request,
            title=f"{SITE_NAME} — {_('архив спортивных фотографий')}",
            append_site_name=False,
            image_path=HOME_OG_IMAGE,
            image_alt=_("Бейсбольный стадион МГУ в Москве"),
        ),
        "jsonld_blocks": compact(website_schema(request)),
    }
    return render(request, "core/home.html", context)


@require_GET
def rules(request):
    """Правила сервиса: короткий текст, на который ссылается загрузка фото.

    Страница открыта анонимно: человек читает правила до регистрации,
    а не после. Полное пользовательское соглашение — этап 4, поэтому здесь
    только то, что нужно знать перед загрузкой: что публикуем, чего не
    публикуем и как сообщить о нарушении.
    """
    context = {
        "meta": page_meta(
            request,
            title=_("Правила сервиса"),
            description=_(
                "Что публикует SportMemo, чего в архиве не будет и как "
                "сообщить об ошибке или нарушении прав."
            ),
        ),
        "breadcrumbs": [
            {"url": reverse("core:home"), "label": _("Главная")},
            {"label": _("Правила сервиса")},
        ],
    }
    return render(request, "core/rules.html", context)


@require_GET
def about(request):
    """О проекте и о том, как помочь: страница открыта анонимно.

    Ссылка на сервис взносов и контакт передаются из представления,
    а не глобальным процессором: они нужны одной странице, и общий контекст
    тянул бы их на каждую. Пустая ссылка — штатное состояние: кнопки нет,
    остаётся контакт.
    """
    context = {
        "donate_url": settings.SPORTMEMO_DONATE_URL,
        "contact_email": settings.SPORTMEMO_CONTACT_EMAIL,
        "meta": page_meta(
            request,
            title=_("О проекте"),
            description=_(
                "Кто ведёт архив SportMemo, зачем он нужен и как помочь "
                "материалами, временем или добровольным взносом."
            ),
        ),
        "breadcrumbs": [
            {"url": reverse("core:home"), "label": _("Главная")},
            {"label": _("О проекте")},
        ],
    }
    return render(request, "core/about.html", context)


def _legal_page(request, template, *, title, description):
    """Общее для трёх юридических страниц: метатеги и крошки.

    Пока текст не утверждён юристом (`SPORTMEMO_LEGAL_DRAFT`), страница
    закрыта от индексации: черновик документа не должен попасть в выдачу,
    но по ссылке из формы регистрации открывается свободно — человек читает
    документ до того, как даёт согласие.
    """
    context = {
        "meta": page_meta(
            request,
            title=title,
            description=description,
            noindex=settings.SPORTMEMO_LEGAL_DRAFT,
        ),
        "breadcrumbs": [
            {"url": reverse("core:home"), "label": _("Главная")},
            {"label": title},
        ],
    }
    return render(request, template, context)


@require_GET
def privacy(request):
    """Политика конфиденциальности, включая раздел согласия `#consent`."""
    return _legal_page(
        request,
        "core/privacy.html",
        title=_("Политика конфиденциальности"),
        description=_(
            "Как SportMemo обрабатывает персональные данные, зачем они нужны "
            "и что вы можете потребовать."
        ),
    )


@require_GET
def terms(request):
    """Пользовательское соглашение: права на фото и правила сервиса."""
    return _legal_page(
        request,
        "core/terms.html",
        title=_("Пользовательское соглашение"),
        description=_(
            "Правила пользования SportMemo: что можно загружать, какие права "
            "вы передаёте и как принимаются решения."
        ),
    )


@require_GET
def data_deletion(request):
    """Удаление данных: что удаляется, что остаётся и как потребовать."""
    return _legal_page(
        request,
        "core/data_deletion.html",
        title=_("Удаление данных"),
        description=_(
            "Что происходит с данными после удаления аккаунта и как "
            "потребовать удаления конкретного снимка или имени."
        ),
    )


@require_GET
def year_list(request):
    """Годы архива: только те, в которых есть видимые фото.

    Источник тот же, что у счётчика «лет в архиве» на главной: иначе числа
    на двух страницах разойдутся.
    """
    years = (
        visible_photos()
        .exclude(year__isnull=True)
        .values("year")
        .annotate(total=Count("pk"))
        .order_by("-year")
    )
    context = {
        "years": years,
        "meta": page_meta(
            request,
            title=_("Годы"),
            description=_(
                "Хронология архива SportMemo: годы и фотографии каждого года."
            ),
        ),
        "breadcrumbs": [
            {"url": reverse("core:home"), "label": _("Главная")},
            {"label": _("Годы")},
        ],
    }
    return render(request, "core/year_list.html", context)


@require_GET
def year_detail(request, year):
    """Фотографии одного года и события этого года.

    Года без видимых фото в архиве не существует: отдаём 404, а не пустую
    страницу — иначе поисковики проиндексируют бесконечные пустые годы.
    """
    photos = with_people_flag(visible_photos().filter(year=year)).select_related(
        "team", "event"
    )
    if not photos.exists():
        raise Http404("Год не найден в архиве")

    # Модель импортируется внутри функции: на уровне модуля это дало бы
    # зависимость `core` → `catalog` и риск цикла (правило `shortcuts`).
    from apps.catalog.models import Event

    # Событий в году обычно немного, поэтому блок выводится без пагинации.
    events = (
        Event.public.published()
        .filter(year=year)
        .select_related("sport")
        .annotate(photos_total=photos_count())
        .order_by(F("year").desc(nulls_last=True), "name")
    )

    context = {
        "year": year,
        # Порядок и размер порции обязаны совпадать с htmx-фрагментом:
        # вторая порция подгружается отдельным запросом.
        "page_obj": paginate(
            request, photos.order_by(*PHOTO_ORDERING), PHOTO_PAGE_SIZE
        ),
        # Год не лежит в `request.GET`, поэтому фильтр для кнопки
        # «показать ещё» передаётся в галерею явно.
        "gallery_query": QueryDict(f"year={year}"),
        "events": events,
        "meta": page_meta(
            request,
            title=_("%(year)s год") % {"year": year},
            description=_("Фотографии %(year)s года в архиве SportMemo.")
            % {"year": year},
        ),
        "breadcrumbs": [
            {"url": reverse("core:home"), "label": _("Главная")},
            {"url": reverse("core:year_list"), "label": _("Годы")},
            {"label": _("%(year)s год") % {"year": year}},
        ],
    }
    return render(request, "core/year_detail.html", context)
