"""Тесты поиска по списку людей и SEO при поисковом запросе.

Поиск идёт через `search_vector` и `build_search_query()` — то же правило,
что у общего поиска. Поэтому модуль работает только на PostgreSQL (`tsvector`)
и на других СУБД пропускается целиком.
"""

import html as html_module
import re
from urllib.parse import urlencode

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from apps.catalog.models import NameVisibility
from apps.catalog.person_list import PERSON_PAGE_SIZE
from apps.core.models import Status
from tests.factories import (
    PersonFactory,
    PhotoFactory,
    PhotoPersonFactory,
    TeamFactory,
    TeamMembershipFactory,
)

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.skipif(
        connection.vendor != "postgresql",
        reason="Поиск работает только на PostgreSQL (tsvector)",
    ),
]

PEOPLE_URL = reverse("catalog:person_list")


def published_person(**kwargs):
    kwargs.setdefault("status", Status.PUBLISHED)
    return PersonFactory(**kwargs)


def listed_pks(response):
    return [person.pk for person in response.context["page_obj"].object_list]


def search(client, value, **params):
    return client.get(PEOPLE_URL, {"q": value, **params})


def canonical_href(html):
    match = re.search(r'<link rel="canonical" href="([^"]*)"', html)
    return html_module.unescape(match.group(1)) if match else None


def og_url(html):
    match = re.search(r'<meta property="og:url" content="([^"]*)"', html)
    return html_module.unescape(match.group(1)) if match else None


def robots_content(html):
    match = re.search(r'<meta name="robots" content="([^"]*)"', html)
    return match.group(1) if match else None


class TestSearch:
    """Что находит поиск по списку людей."""

    def test_finds_by_first_name(self, client):
        person = published_person(first_name="Сергей", last_name="Иванов")

        assert listed_pks(search(client, "Сергей")) == [person.pk]

    def test_finds_by_last_name(self, client):
        person = published_person(first_name="Сергей", last_name="Иванов")

        assert listed_pks(search(client, "Иванов")) == [person.pk]

    def test_search_is_case_insensitive(self, client):
        person = published_person(first_name="Сергей", last_name="Иванов")

        assert listed_pks(search(client, "иванов")) == [person.pk]

    def test_e_and_yo_match(self, client):
        person = published_person(first_name="Семён", last_name="Семёнов")

        assert listed_pks(search(client, "Семенов")) == [person.pk]

    @pytest.mark.parametrize("value", ["Иванов Сергей", "Сергей Иванов"])
    def test_word_order_does_not_matter(self, client, value):
        person = published_person(first_name="Сергей", last_name="Иванов")

        assert listed_pks(search(client, value)) == [person.pk]

    def test_partial_words_match(self, client):
        person = published_person(first_name="Сергей", last_name="Иванов")

        assert listed_pks(search(client, "Серг Иван")) == [person.pk]

    def test_only_published_people_are_found(self, client):
        PersonFactory(first_name="Сергей", last_name="Иванов", status=Status.DRAFT)

        assert listed_pks(search(client, "Иванов")) == []

    def test_other_people_are_not_found(self, client):
        published_person(first_name="Пётр", last_name="Петров")

        assert listed_pks(search(client, "Иванов")) == []


class TestNameVisibilityInSearch:
    """Поиск не раскрывает скрытые части имени."""

    def test_first_name_only_found_by_first_name(self, client):
        person = published_person(
            first_name="Сергей",
            last_name="Иванов",
            name_visibility=NameVisibility.FIRST_NAME_ONLY,
        )

        assert listed_pks(search(client, "Сергей")) == [person.pk]

    def test_first_name_only_not_found_by_last_name(self, client):
        published_person(
            first_name="Сергей",
            last_name="Иванов",
            name_visibility=NameVisibility.FIRST_NAME_ONLY,
        )

        assert listed_pks(search(client, "Иванов")) == []

    def test_first_name_only_not_found_by_middle_name(self, client):
        published_person(
            first_name="Сергей",
            last_name="Иванов",
            middle_name="Петрович",
            name_visibility=NameVisibility.FIRST_NAME_ONLY,
        )

        assert listed_pks(search(client, "Петрович")) == []

    def test_hidden_person_is_not_found(self, client):
        published_person(
            first_name="Сергей",
            last_name="Иванов",
            name_visibility=NameVisibility.HIDDEN,
        )

        assert listed_pks(search(client, "Сергей")) == []


class TestSearchWithFilters:
    """Поиск работает вместе с остальными фильтрами."""

    def test_query_with_team_filter(self, client):
        team = TeamFactory(status=Status.PUBLISHED)
        other_team = TeamFactory(status=Status.PUBLISHED)
        person = published_person(first_name="Сергей", last_name="Иванов")
        TeamMembershipFactory(team=team, person=person)
        # Вторая команда попадает в справочник, только если с ней связан
        # видимый человек: иначе фильтр посчитал бы её невалидной.
        TeamMembershipFactory(team=other_team, person=published_person())

        found = search(client, "Иванов", team=team.pk)
        missed = search(client, "Иванов", team=other_team.pk)

        assert listed_pks(found) == [person.pk]
        assert listed_pks(missed) == []

    def test_query_with_year_filter(self, client):
        person = published_person(first_name="Сергей", last_name="Иванов")
        PhotoPersonFactory(photo=PhotoFactory(year=1994), person=person)
        other = published_person()
        PhotoPersonFactory(photo=PhotoFactory(year=1995), person=other)

        found = search(client, "Иванов", year="1994")
        missed = search(client, "Иванов", year="1995")

        assert listed_pks(found) == [person.pk]
        assert listed_pks(missed) == []


class TestGarbageQuery:
    """Мусор в поиске не даёт выдачу и не ломает страницу."""

    def test_punctuation_only_gives_empty_list(self, client):
        published_person(first_name="Сергей", last_name="Иванов")

        response = search(client, "!!!")

        assert response.status_code == 200
        assert listed_pks(response) == []

    def test_punctuation_only_shows_empty_state(self, client):
        published_person(first_name="Сергей", last_name="Иванов")

        html = search(client, "!!!").content.decode()

        assert "Ничего не найдено" in html


class TestPagination:
    def test_pagination_keeps_query(self, client):
        for index in range(PERSON_PAGE_SIZE + 1):
            published_person(first_name=f"Сергей{index:03d}", last_name="Иванов")

        response = search(client, "Сергей")
        html = response.content.decode()

        assert len(response.context["page_obj"]) == PERSON_PAGE_SIZE
        assert "page=2" in html
        assert urlencode({"q": "Сергей"}) in html

    def test_second_page_has_same_results(self, client):
        for index in range(PERSON_PAGE_SIZE + 1):
            published_person(first_name=f"Сергей{index:03d}", last_name="Иванов")

        response = search(client, "Сергей", page=2)

        assert len(response.context["page_obj"]) == 1


class TestSeo:
    """Страница с поисковым запросом не индексируется и не имеет canonical."""

    def test_query_page_is_noindex_follow(self, client):
        published_person(first_name="Сергей", last_name="Иванов")

        html = search(client, "Иванов").content.decode()

        assert robots_content(html) == "noindex, follow"

    def test_query_page_has_no_canonical(self, client):
        published_person(first_name="Сергей", last_name="Иванов")

        html = search(client, "Иванов").content.decode()

        assert canonical_href(html) is None
        assert '<link rel="canonical"' not in html

    def test_query_page_og_url_is_current_address(self, client):
        published_person(first_name="Сергей", last_name="Иванов")

        html = search(client, "Иванов").content.decode()

        expected = f"http://testserver{PEOPLE_URL}?{urlencode({'q': 'Иванов'})}"
        assert og_url(html) == expected

    def test_without_query_has_canonical(self, client):
        html = client.get(PEOPLE_URL).content.decode()

        assert canonical_href(html) == f"http://testserver{PEOPLE_URL}"
        assert robots_content(html) is None


class TestEmptyState:
    """Пустой экран предлагает сброс и поиск по всему архиву."""

    def test_empty_result_shows_both_buttons(self, client):
        published_person(first_name="Пётр", last_name="Петров")

        html = search(client, "Иванов").content.decode()

        assert "Ничего не найдено" in html
        assert "Сбросить фильтры и искать по всему списку людей" in html
        assert "Искать по всему архиву" in html

    def test_search_url_links_to_archive_search(self, client):
        published_person(first_name="Пётр", last_name="Петров")

        response = search(client, "Иванов")
        html = response.content.decode()

        expected = f"/search/?{urlencode({'q': 'Иванов'})}"
        assert response.context["filters"].search_url == expected
        assert expected in html

    def test_search_url_absent_without_query(self, client):
        response = client.get(PEOPLE_URL)

        assert response.context["filters"].search_url == ""
        assert "Искать по всему архиву" not in response.content.decode()


class TestPanel:
    def test_search_field_is_rendered(self, client):
        response = search(client, "Иванов")
        html = response.content.decode()

        assert 'type="search"' in html
        assert 'name="q"' in html
        assert 'value="Иванов"' in html

    def test_active_count_counts_only_filters(self, client):
        team = TeamFactory(status=Status.PUBLISHED)
        person = published_person(first_name="Сергей", last_name="Иванов")
        TeamMembershipFactory(team=team, person=person)
        response = search(client, "Иванов", team=team.pk)

        assert response.context["filters"].active_count == 1
        assert response.context["filters"].has_active is True

    def test_query_makes_panel_active(self, client):
        response = search(client, "Иванов")

        assert response.context["filters"].has_active is True
        assert response.context["filters"].active_count == 0


class TestQueryCount:
    def test_query_count_does_not_grow_with_people(self, client):
        first = published_person(first_name="Сергей", last_name="Иванов")
        PhotoPersonFactory(photo=PhotoFactory(), person=first)

        def count_queries():
            with CaptureQueriesContext(connection) as ctx:
                response = search(client, "Иванов")
            assert response.status_code == 200
            return len(ctx)

        # Прогрев: первый запрос загружает ContentType и прочий кеш.
        count_queries()
        small = count_queries()

        for index in range(12):
            person = published_person(
                first_name=f"Сергей{index:02d}", last_name="Иванов"
            )
            PhotoPersonFactory(photo=PhotoFactory(), person=person)

        assert count_queries() == small
