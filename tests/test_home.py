"""Тесты главной страницы и каркаса сайта.

Проверяем код ответа и ключевые блоки, а не вёрстку: разметка меняется
чаще, чем смысл страницы.
"""

from pathlib import Path

import pytest
from django.conf import settings
from django.contrib.sites.models import Site
from django.urls import reverse

from apps.core.models import Status
from apps.core.views import HOME_PHOTO_LIMIT
from tests.factories import PhotoFactory, TeamFactory

pytestmark = pytest.mark.django_db


class TestHome:
    def test_opens_anonymously(self, client):
        response = client.get(reverse("core:home"))

        assert response.status_code == 200
        assert b"SportMemo" in response.content

    def test_contains_stats_block(self, client, photo):
        response = client.get(reverse("core:home"))
        html = response.content.decode()

        assert "archive-stats" in html
        assert "команд" in html
        assert "фотографий" in html
        assert "лет в архиве" in html

    def test_stats_count_only_published(self, client, baseball, user):
        TeamFactory(sport=baseball, created_by=user, status=Status.PUBLISHED)
        TeamFactory(sport=baseball, created_by=user, status=Status.DRAFT)
        TeamFactory(sport=baseball, created_by=user, status=Status.HIDDEN)

        response = client.get(reverse("core:home"))

        assert response.context["stats"]["teams"] == 1

    def test_stats_count_only_visible_photos(self, client):
        PhotoFactory(year=1994)
        PhotoFactory(year=1996, status=Status.DRAFT)

        response = client.get(reverse("core:home"))

        assert response.context["stats"]["photos"] == 1

    def test_stats_count_unique_years(self, client):
        PhotoFactory(year=1994)
        PhotoFactory(year=1994)
        PhotoFactory(year=2003)
        PhotoFactory(year=None)

        response = client.get(reverse("core:home"))

        assert response.context["stats"]["years"] == 2

    def test_shows_latest_photos(self, client, photo):
        response = client.get(reverse("core:home"))

        assert photo in response.context["latest_photos"]

    def test_photo_limit_is_respected(self, client):
        for _ in range(HOME_PHOTO_LIMIT + 3):
            PhotoFactory()

        response = client.get(reverse("core:home"))

        assert len(response.context["latest_photos"]) == HOME_PHOTO_LIMIT

    def test_draft_photos_are_not_shown(self, client):
        visible = PhotoFactory()
        draft = PhotoFactory(status=Status.DRAFT)

        response = client.get(reverse("core:home"))
        shown = list(response.context["latest_photos"])

        assert visible in shown
        assert draft not in shown

    def test_photo_without_rights_is_shown(self, client):
        """Права проверяет автор, а не сервер: флаг видимость не меняет."""
        without_rights = PhotoFactory(rights_confirmed=False)

        response = client.get(reverse("core:home"))

        assert without_rights in response.context["latest_photos"]

    def test_empty_archive_shows_empty_state(self, client):
        response = client.get(reverse("core:home"))
        html = response.content.decode()

        assert response.status_code == 200
        assert "Архив пока пуст" in html

    def test_gallery_has_more_button(self, client):
        for _ in range(HOME_PHOTO_LIMIT + 1):
            PhotoFactory()

        response = client.get(reverse("core:home"))
        html = response.content.decode()

        assert response.context["page_obj"].has_next()
        assert "Показать ещё" in html

    def test_second_page_shows_next_portion(self, client):
        for _ in range(HOME_PHOTO_LIMIT + 1):
            PhotoFactory()

        response = client.get(reverse("core:home"), {"page": 2})

        assert len(response.context["latest_photos"]) == 1

    def test_recent_block_is_present_but_hidden(self, client):
        """Блок «Вы недавно смотрели» рисует браузер: в разметке он пуст."""
        html = client.get(reverse("core:home")).content.decode()

        assert 'id="recent-photos"' in html
        assert "Вы недавно смотрели" in html
        assert "js/recent-photos.js" in html

    def test_has_search_form_and_section_links(self, client):
        response = client.get(reverse("core:home"))
        html = response.content.decode()

        assert reverse("search:index") in html
        assert reverse("catalog:team_list") in html
        assert reverse("core:year_list") in html


class TestHomeHero:
    """Сцена главной: фото стадиона под hero, швом и плитками.

    Тему переключает кнопка (`data-bs-theme`), поэтому день и ночь —
    два `<picture>`, а не `prefers-color-scheme`. Оба кадра с `srcset`,
    иначе мобильный получил бы десктопный файл.
    """

    def test_day_and_night_frames_are_present(self, client):
        html = client.get(reverse("core:home")).content.decode()

        assert "home-stage__photo--day" in html
        assert "home-stage__photo--night" in html
        assert "hero-day-960.webp" in html
        assert "hero-night-960.webp" in html

    def test_photo_covers_hero_and_tiles(self, client):
        """Фото — фон всей сцены, а не только заголовка.

        Иначе кадр обрезался по небу и мачтам, и поля стадиона не было
        видно. Проверяем порядок: сцена открывается раньше плиток.
        """
        html = client.get(reverse("core:home")).content.decode()

        assert html.index('class="home-stage"') < html.index("home-stage__media")
        assert html.index("home-stage__media") < html.index('class="entry-tiles"')

    def test_images_have_srcset_and_sizes(self, client):
        html = client.get(reverse("core:home")).content.decode()

        assert "hero-day-640.webp 640w" in html
        assert "hero-day-1576.webp 1576w" in html
        assert "hero-day-1200.avif" in html
        assert 'sizes="(min-width: 1320px) 1320px, 100vw"' in html

    def test_image_has_alt_and_dimensions(self, client):
        html = client.get(reverse("core:home")).content.decode()

        assert "Бейсбольный стадион МГУ в Москве" in html
        assert 'width="1576" height="998"' in html

    def test_images_are_lazy(self, client):
        """Lazy не даёт скачать кадр в сепии, где сцена скрыта.

        Фото — фон, а не контент: `fetchpriority` на lazy-картинке
        не действует, а `eager` тянул бы десятки килобайт в сепии,
        где фотографии нет вовсе.
        """
        html = client.get(reverse("core:home")).content.decode()

        assert html.count('loading="lazy"') >= 2
        assert "fetchpriority" not in html

    def test_theme_selectors_target_the_same_html_element(self):
        """`theme-baseball` висит на `<html>`, а не внутри него.

        Селектор `html[data-bs-theme="light"] .theme-baseball` (с пробелом)
        не совпадает ни с чем: день и ночь показывались одновременно,
        и поверх дневного кадра оставался ночной. Ошибка уже случалась,
        поэтому проверяем слитную запись.
        """
        css = (Path(settings.BASE_DIR) / "static/css/theme-baseball.css").read_text()

        assert 'html[data-bs-theme="light"].theme-baseball' in css
        assert 'html[data-bs-theme="dark"].theme-baseball' in css
        assert 'html[data-bs-theme="light"] .theme-baseball' not in css
        assert 'html[data-bs-theme="dark"] .theme-baseball' not in css


class TestBaseTemplate:
    def test_theme_attribute_and_scripts(self, client):
        html = client.get(reverse("core:home")).content.decode()

        assert 'data-bs-theme="light"' in html
        assert "theme-sepia" in html
        assert "vendor/bootstrap/css/bootstrap.min.css" in html
        assert "vendor/bootstrap-icons/bootstrap-icons.min.css" in html
        assert "vendor/htmx/htmx.min.js" in html
        assert "vendor/alpine/alpine.min.js" in html
        assert "js/gallery.js" in html
        assert "css/sportmemo.css" in html
        assert "css/theme-baseball.css" in html
        assert "js/theme.js" in html

    def test_gallery_script_loads_after_htmx(self, client):
        """Скрипт галереи слушает события htmx: порядок подключения важен."""
        html = client.get(reverse("core:home")).content.decode()

        assert html.index("vendor/htmx/htmx.min.js") < html.index("js/gallery.js")

    def test_theme_script_runs_before_head_end(self, client):
        html = client.get(reverse("core:home")).content.decode()

        assert html.index("sportmemo-theme") < html.index("</head>")

    def test_style_script_runs_before_head_end(self, client):
        """Вторая ось читается до отрисовки: иначе бейсбол мигнёт сепией."""
        html = client.get(reverse("core:home")).content.decode()

        assert html.index("sportmemo-style") < html.index("</head>")

    def test_scoreboard_script_is_loaded(self, client):
        """Перелистывание цифр — единственная анимация на скрипте.

        Без него табло просто показывает числа, поэтому проверяем
        подключение, а не разметку класса: классы ставит сам скрипт.
        """
        html = client.get(reverse("core:home")).content.decode()

        assert "js/scoreboard.js" in html
        assert "data-scoreboard" in html

    def test_navbar_has_links(self, client):
        html = client.get(reverse("core:home")).content.decode()

        for name in ("catalog:team_list", "catalog:event_list", "core:year_list"):
            assert reverse(name) in html

    def test_footer_shows_version(self, client):
        from django.conf import settings

        html = client.get(reverse("core:home")).content.decode()

        assert f"v{settings.VERSION}" in html

    def test_login_link_for_anonymous(self, client):
        html = client.get(reverse("core:home")).content.decode()

        assert reverse("account_login") in html

    def test_no_template_comment_leaks_into_html(self, client, photo):
        """`{# ... #}` в Django работает только в одной строке.

        Многострочный комментарий не распознаётся, и его текст попадает
        в HTML — так комментарий из партиала утекал на страницу.
        """
        for name in ("core:home", "core:year_list", "catalog:team_list"):
            html = client.get(reverse(name)).content.decode()
            assert "{#" not in html, name


class TestNavbarSearch:
    """Форма поиска в navbar ведёт на настоящую страницу результатов."""

    def test_form_action_points_to_search_page(self, client):
        html = client.get(reverse("core:home")).content.decode()

        assert f'action="{reverse("search:index")}"' in html

    def test_search_link_is_not_a_placeholder(self, client):
        html = client.get(reverse("search:index")).content.decode()

        assert "Раздел в разработке" not in html


class TestSiteDomain:
    def test_domain_is_set_by_migration(self):
        site = Site.objects.get(pk=1)

        assert site.domain == "sportmemo.ru"
        assert site.name == "SportMemo"
