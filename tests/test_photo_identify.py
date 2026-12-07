"""Тесты блока «Чего не хватает» и страницы «Помогите опознать».

Здесь проверяется вклад сообщества: где видно, чего не хватает, и как
неполные фото попадают в галереи и на страницу помощи.
"""

import html as html_module
import re
from urllib.parse import quote

import pytest
from django.db import connection
from django.template.loader import render_to_string
from django.test import RequestFactory
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from apps.core.models import Status
from apps.core.shortcuts import visible_photos, with_people_flag
from apps.photos.identify import identify_filters, identify_photos
from apps.photos.models import PhotoTeam, SourceOrigin
from tests.factories import (
    EventFactory,
    PersonFactory,
    PhotoFactory,
    PhotoPersonFactory,
    SourceFactory,
    TeamFactory,
    UserFactory,
)

pytestmark = pytest.mark.django_db


def render_card(photo):
    return render_to_string("photos/partials/card.html", {"photo": photo})


class TestPeopleFlagAnnotation:
    def test_marks_photos_with_and_without_people(self):
        with_person = PhotoFactory()
        without_person = PhotoFactory()
        PhotoPersonFactory(photo=with_person, person=PersonFactory())

        flags = {
            photo.pk: photo.has_people for photo in with_people_flag(visible_photos())
        }

        assert flags[with_person.pk] is True
        assert flags[without_person.pk] is False


class TestIdentifyBadge:
    def _annotated(self, photo):
        return with_people_flag(visible_photos()).get(pk=photo.pk)

    def test_badge_shown_for_photo_without_people(self):
        photo = self._annotated(PhotoFactory())

        assert "Помогите опознать" in render_card(photo)

    def test_no_badge_for_photo_with_person(self):
        photo = PhotoFactory()
        PhotoPersonFactory(photo=photo, person=PersonFactory())

        assert "Помогите опознать" not in render_card(self._annotated(photo))

    def test_no_badge_without_annotation(self):
        """Карточка без `with_people_flag` не должна врать про людей."""
        assert "Помогите опознать" not in render_card(PhotoFactory())


class TestGalleryQueryCount:
    def test_query_count_does_not_grow_with_cards(self, client):
        PhotoFactory()
        with CaptureQueriesContext(connection) as one:
            client.get(reverse("photos:grid"))

        for _ in range(19):
            PhotoFactory()

        with CaptureQueriesContext(connection) as twenty:
            client.get(reverse("photos:grid"))

        assert len(twenty) == len(one)


class TestIdentifyQueryCount:
    """Страница помощи не делает запрос на карточку.

    Карточки рисуются одним компонентом, поэтому число запросов обязано
    зависеть от фильтра, а не от порции. Иначе на 24 снимках страница
    станет заметно медленнее архива.
    """

    def test_query_count_does_not_grow_with_cards(self, client):
        PhotoFactory(title="", caption="")
        with CaptureQueriesContext(connection) as one:
            client.get(reverse("photos:identify"))

        for _ in range(23):
            PhotoFactory(title="", caption="")

        with CaptureQueriesContext(connection) as many:
            client.get(reverse("photos:identify"))

        assert len(many) == len(one)


def _full_photo(**kwargs):
    """Фото, у которого заполнены все семь полей данных."""
    fields = {
        "title": "Финал",
        "caption": "Подача",
        "year": 1994,
        "taken_date": "1994-07-01",
        "team": TeamFactory(),
        "event": EventFactory(),
        "source": SourceFactory(),
    }
    fields.update(kwargs)
    return PhotoFactory(**fields)


class TestMissingBlock:
    """Блок «Чего не хватает» на странице фото."""

    def _html(self, client, photo):
        return client.get(
            reverse("photos:photo_detail", args=[photo.pk])
        ).content.decode()

    def test_anonymous_sees_missing_items(self, client):
        photo = PhotoFactory(title="", caption="", year=None)

        html = self._html(client, photo)

        assert "Чего не хватает" in html
        assert "Год" in html
        assert "Люди на фото" in html

    def test_link_only_for_signed_in_user(self, client):
        photo = PhotoFactory(title="", caption="", year=None)
        contribute_url = reverse("photos:photo_contribute", args=[photo.pk])

        assert contribute_url not in self._html(client, photo)

        client.force_login(UserFactory())
        html = self._html(client, photo)

        assert contribute_url in html
        assert "Дополнить сведения" in html

    def test_no_block_for_full_photo_with_people(self, client):
        photo = _full_photo()
        PhotoPersonFactory(photo=photo, person=PersonFactory())

        html = self._html(client, photo)

        assert "Чего не хватает" not in html

    def test_full_fields_without_people_ask_for_people(self, client):
        photo = _full_photo()

        html = self._html(client, photo)

        assert "Чего не хватает" in html
        assert "Люди на фото" in html

    def test_no_block_for_draft(self, client):
        photo = PhotoFactory(status=Status.DRAFT, title="", caption="")
        client.force_login(photo.uploaded_by)

        html = self._html(client, photo)

        assert "Чего не хватает" not in html

    def test_block_does_not_query_people_per_item(self, client):
        """Люди предвыбраны: число запросов не растёт с их числом."""
        one = PhotoFactory(title="", caption="")
        PhotoPersonFactory(photo=one, person=PersonFactory())
        with CaptureQueriesContext(connection) as few:
            self._html(client, one)

        many = PhotoFactory(title="", caption="")
        for _ in range(5):
            PhotoPersonFactory(photo=many, person=PersonFactory())
        with CaptureQueriesContext(connection) as more:
            self._html(client, many)

        assert len(more) == len(few)


def _identified_pks():
    return set(identify_photos().values_list("pk", flat=True))


class TestIdentifySelection:
    """Отбор фото для страницы «Помогите опознать»."""

    def test_only_published_incomplete_photos(self):
        incomplete = PhotoFactory(title="", caption="")
        complete = _full_photo()
        PhotoPersonFactory(photo=complete, person=PersonFactory())

        assert _identified_pks() == {incomplete.pk}

    def test_draft_deleted_and_merged_are_excluded(self):
        draft = PhotoFactory(status=Status.DRAFT, title="", caption="")
        deleted = PhotoFactory(title="", caption="", deleted_at=timezone.now())
        merged = PhotoFactory(title="", caption="")
        merged.merge_into(PhotoFactory())

        assert _identified_pks().isdisjoint({draft.pk, deleted.pk, merged.pk})

    def test_complete_without_people_is_included(self):
        photo = _full_photo()

        assert photo.pk in _identified_pks()

    def test_blank_title_counts_as_empty(self):
        photo = _full_photo(title="   ")

        assert photo.pk in _identified_pks()

    def test_source_note_without_origin_does_not_fill_source(self):
        photo = _full_photo(source=None, source_origin="", source_note="От деда")

        assert photo.pk in _identified_pks()


class TestIdentifyFilters:
    """Фильтр по команде на странице помощи."""

    def _filters(self, params=None):
        request = RequestFactory().get("/photos/identify/", params or {})
        return identify_filters(request)

    def test_options_only_from_incomplete_photos_by_name(self):
        full_team = TeamFactory(name="Ястребы")
        full_photo = PhotoFactory(team=full_team, **self._full_fields())
        PhotoPersonFactory(photo=full_photo, person=PersonFactory())

        first = TeamFactory(name="Вымпел")
        second = TeamFactory(name="Динамо")
        PhotoFactory(team=first, title="", caption="")
        PhotoFactory(team=second, title="", caption="")

        labels = [option.label for option in self._filters().options]

        assert labels == ["Вымпел", "Динамо"]
        assert full_team.name not in labels

    def test_invalid_team_is_not_applied(self):
        PhotoFactory(title="", caption="")
        filters = self._filters({"team": "no-such-team"})

        assert filters.selected == ""
        assert "team" not in filters.query
        assert filters.queryset.count() == 1

    def test_selected_team_narrows_and_is_marked(self):
        chosen = TeamFactory(name="Вымпел")
        other = TeamFactory(name="Динамо")
        PhotoFactory(team=chosen, title="", caption="")
        PhotoFactory(team=other, title="", caption="")

        filters = self._filters({"team": chosen.slug})

        assert filters.selected == chosen.slug
        assert filters.query["team"] == chosen.slug
        teams = list(filters.queryset.values_list("team__slug", flat=True))
        assert teams == [chosen.slug]
        selected = [option for option in filters.options if option.selected]
        assert [option.value for option in selected] == [chosen.slug]
        assert filters.reset_url == "/photos/identify/"

    def test_options_include_extra_team(self):
        """Вторая команда на снимке должна попасть в справочник фильтра."""
        extra = TeamFactory(name="Акулы")
        photo = PhotoFactory(title="", caption="")
        PhotoTeam.objects.create(photo=photo, team=extra)

        labels = [option.label for option in self._filters().options]

        assert "Акулы" in labels

    def test_extra_team_filter_narrows_list(self):
        extra = TeamFactory(name="Акулы")
        inside = PhotoFactory(title="", caption="")
        PhotoTeam.objects.create(photo=inside, team=extra)
        outside = PhotoFactory(title="", caption="")

        filters = self._filters({"team": extra.slug})

        pks = set(filters.queryset.values_list("pk", flat=True))
        assert pks == {inside.pk}
        assert outside.pk not in pks

    @staticmethod
    def _full_fields():
        return {
            "title": "Финал",
            "caption": "Подача",
            "year": 1994,
            "taken_date": "1994-07-01",
            "event": EventFactory(),
            "source": SourceFactory(),
        }


class TestIdentifyPage:
    """Страница `/photos/identify/` и её htmx-фрагмент."""

    def _get(self, client, params=None):
        return client.get(reverse("photos:identify"), params or {})

    def _html(self, client, params=None):
        return self._get(client, params).content.decode()

    def _detail_url(self, photo):
        return reverse("photos:photo_detail", args=[photo.pk])

    def test_page_opens_anonymously(self, client):
        PhotoFactory(title="", caption="")

        response = self._get(client)

        assert response.status_code == 200
        assert "Помогите опознать" in response.content.decode()

    def test_lists_only_incomplete_photos(self, client):
        incomplete = PhotoFactory(title="", caption="")
        complete = _full_photo()
        PhotoPersonFactory(photo=complete, person=PersonFactory())

        html = self._html(client)

        assert self._detail_url(incomplete) in html
        assert self._detail_url(complete) not in html

    def test_draft_stays_out_of_list_and_team_filter(self, client):
        """Черновик не утекает ни в общий список, ни по фильтру команды."""
        team = TeamFactory(name="Вымпел")
        draft = PhotoFactory(status=Status.DRAFT, team=team, title="", caption="")
        published = PhotoFactory(team=team, title="", caption="")

        plain = self._html(client)
        filtered = self._html(client, {"team": team.slug})

        assert self._detail_url(draft) not in plain
        assert self._detail_url(draft) not in filtered
        assert self._detail_url(published) in filtered

    def test_merged_photo_stays_out_of_list(self, client):
        """Слитый дубликат отдаёт 301, но в списке помощи ему не место."""
        merged = PhotoFactory(title="", caption="")
        merged.merge_into(PhotoFactory(title="", caption=""))

        html = self._html(client)

        assert self._detail_url(merged) not in html

    def test_team_filter_narrows_list(self, client):
        chosen = TeamFactory(name="Вымпел")
        other = TeamFactory(name="Динамо")
        in_team = PhotoFactory(team=chosen, title="", caption="")
        out_team = PhotoFactory(team=other, title="", caption="")

        html = self._html(client, {"team": chosen.slug})

        assert self._detail_url(in_team) in html
        assert self._detail_url(out_team) not in html

    def test_reset_filter_returns_full_list(self, client):
        chosen = TeamFactory(name="Вымпел")
        PhotoFactory(team=chosen, title="", caption="")
        PhotoFactory(title="", caption="")

        response = self._get(client, {"team": chosen.slug})
        reset_url = response.context["filters"].reset_url

        assert response.context["page_obj"].paginator.count == 1
        assert self._get(client, {}).context["page_obj"].paginator.count == 2
        assert reset_url == reverse("photos:identify")

    def test_first_page_has_24_cards(self, client):
        for _ in range(25):
            PhotoFactory(title="", caption="")

        response = self._get(client)
        page_obj = response.context["page_obj"]

        assert page_obj.paginator.per_page == 24
        assert page_obj.paginator.count == 25
        assert len(page_obj.object_list) == 24

    def test_second_page_without_javascript(self, client):
        for _ in range(25):
            PhotoFactory(title="", caption="")

        response = self._get(client, {"page": 2})

        assert response.status_code == 200
        assert len(response.context["page_obj"].object_list) == 1

    def test_grid_fragment_keeps_identify_selection(self, client):
        incomplete = PhotoFactory(title="", caption="")
        complete = _full_photo()
        PhotoPersonFactory(photo=complete, person=PersonFactory())

        html = client.get(reverse("photos:grid"), {"identify": "1"}).content.decode()

        assert self._detail_url(incomplete) in html
        assert self._detail_url(complete) not in html

    def test_more_link_carries_identify_and_team(self, client):
        team = TeamFactory(name="Вымпел")
        for _ in range(25):
            PhotoFactory(team=team, title="", caption="")

        html = self._html(client, {"team": team.slug})

        assert "identify=1" in html
        assert quote(team.slug, safe="") in html

    def test_empty_list_shows_message(self, client):
        complete = _full_photo()
        PhotoPersonFactory(photo=complete, person=PersonFactory())

        html = self._html(client)

        assert "нет неполных фотографий" in html
        assert 'class="photo-grid"' not in html


def canonical_href(html):
    match = re.search(r'<link rel="canonical" href="([^"]*)"', html)
    return html_module.unescape(match.group(1)) if match else None


def robots_content(html):
    match = re.search(r'<meta name="robots" content="([^"]*)"', html)
    return match.group(1) if match else None


class TestIdentifySeo:
    """Страница помощи индексируется и находится по ссылкам.

    Цель архива — чтобы снимок нашли: страница с неполными фото должна
    попадать в поиск и открываться с футера, а не жить по прямому адресу.
    """

    def _html(self, client, params=None):
        return client.get(reverse("photos:identify"), params or {}).content.decode()

    def test_meta_tags_and_no_noindex(self, client):
        html = self._html(client)

        assert "<title>Помогите опознать — SportMemo</title>" in html
        assert 'name="description"' in html
        assert robots_content(html) is None

    def test_canonical_keeps_team_and_drops_junk(self, client):
        team = TeamFactory(name="Вымпел")
        PhotoFactory(team=team, title="", caption="")

        html = self._html(client, {"team": team.slug, "junk": "abc", "page": 2})

        expected = (
            f"http://testserver{reverse('photos:identify')}"
            f"?team={quote(team.slug, safe='')}"
        )
        assert canonical_href(html) == expected

    def test_canonical_of_first_page_is_plain(self, client):
        html = self._html(client)

        assert canonical_href(html) == (
            f"http://testserver{reverse('photos:identify')}"
        )

    def test_address_is_in_sitemap(self, client):
        html = client.get("/sitemap-pages.xml").content.decode()

        assert reverse("photos:identify") in html

    def test_footer_links_to_page(self, client):
        html = client.get(reverse("core:home")).content.decode()

        assert reverse("photos:identify") in html
        assert "Помогите опознать" in html


class TestIdentifyScenario:
    """Сквозной сценарий 6.3: неполное фото становится полным.

    Проверяется путь человека, а не отдельные функции: аноним видит
    пропуски, вошедший заполняет их и отмечает человека, после чего фото
    уходит со страницы помощи и теряет плашку в галерее.
    """

    def test_incomplete_photo_becomes_complete(self, client, baseball):
        author = UserFactory(email="author@example.com")
        photo = PhotoFactory(
            sport=baseball,
            uploaded_by=author,
            title="",
            caption="",
        )
        detail_url = reverse("photos:photo_detail", args=[photo.pk])
        contribute_url = reverse("photos:photo_contribute", args=[photo.pk])
        identify_url = reverse("photos:identify")

        # Аноним видит, чего не хватает, но адреса формы не видит.
        response = client.get(detail_url)
        html = response.content.decode()
        keys = [item.key for item in response.context["missing"]]
        assert "Чего не хватает" in html
        assert "year" in keys
        assert "people" in keys
        assert contribute_url not in html

        # Вошедший видит ссылку и заполняет год первым шагом.
        helper = UserFactory()
        client.force_login(helper)
        assert contribute_url in client.get(detail_url).content.decode()

        client.post(contribute_url, {"year": 1994})

        response = client.get(detail_url)
        keys = [item.key for item in response.context["missing"]]
        assert "year" not in keys
        assert "people" in keys
        assert "Чего не хватает" in response.content.decode()

        # Остальные поля и человек: вклад второго человека, а не автора.
        team = TeamFactory(sport=baseball, status=Status.PUBLISHED)
        event = EventFactory(sport=baseball, status=Status.PUBLISHED)
        person = PersonFactory(status=Status.PUBLISHED)
        client.post(
            contribute_url,
            {
                "title": "Финал",
                "caption": "Подача",
                "taken_date": "1994-07-01",
                "team_name": team.full_name,
                "event_name": str(event),
                "source_origin": SourceOrigin.PERSONAL,
            },
        )
        client.post(
            reverse("photos:photo_person_add", args=[photo.pk]),
            {
                "person_name": person.full_name,
                "role": "player",
                "return_page": "contribute",
            },
        )

        photo.refresh_from_db()
        assert photo.year == 1994
        assert photo.photo_persons.exists()

        # Пропусков не осталось: блок исчез.
        response = client.get(detail_url)
        assert response.context["missing"] == []
        assert "Чего не хватает" not in response.content.decode()

        # Фото ушло со страницы помощи.
        assert photo.get_absolute_url() not in client.get(identify_url).content.decode()

        # В галерее у карточки пропала плашка.
        grid = client.get(reverse("photos:grid")).content.decode()
        assert "Помогите опознать" not in grid
