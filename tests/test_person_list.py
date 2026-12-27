"""Тесты публичного списка людей."""

import re

import pytest
from django.urls import reverse

from apps.catalog.models import NameVisibility
from apps.catalog.person_list import PERSON_PAGE_SIZE, public_people
from apps.core.models import Status
from tests.factories import PersonFactory, PhotoFactory
from tests.utils import make_image_file

pytestmark = pytest.mark.django_db


class TestPublicPeopleOrder:
    def test_first_name_only_sorts_by_last_name_initial(self):
        full = PersonFactory(
            first_name="Яна",
            last_name="Абрамова",
            name_visibility=NameVisibility.FULL,
            status=Status.PUBLISHED,
        )
        only_name = PersonFactory(
            first_name="Аарон",
            last_name="Яковлева",
            name_visibility=NameVisibility.FIRST_NAME_ONLY,
            status=Status.PUBLISHED,
        )

        assert list(public_people()) == [full, only_name]

    def test_hidden_person_is_last(self):
        full = PersonFactory(
            first_name="Яя",
            last_name="Яковлев",
            name_visibility=NameVisibility.FULL,
            status=Status.PUBLISHED,
        )
        hidden = PersonFactory(
            first_name="Аарон",
            last_name="Абрамов",
            name_visibility=NameVisibility.HIDDEN,
            status=Status.PUBLISHED,
        )

        assert list(public_people()) == [full, hidden]

    def test_only_published_people_are_listed(self):
        published = PersonFactory(status=Status.PUBLISHED)
        PersonFactory(status=Status.DRAFT)
        PersonFactory(status=Status.HIDDEN)
        PersonFactory(status=Status.REJECTED)

        assert list(public_people()) == [published]


def published_person(**kwargs):
    return PersonFactory(status=Status.PUBLISHED, **kwargs)


class TestPersonListPage:
    def test_opens_anonymously(self, client):
        response = client.get(reverse("catalog:person_list"))

        assert response.status_code == 200

    def test_shows_published_person(self, client):
        person = published_person(first_name="Иван", last_name="Петров")

        html = client.get(reverse("catalog:person_list")).content.decode()

        assert "Иван Петров" in html
        assert person.get_absolute_url() in html

    def test_hides_unpublished_people(self, client, user):
        PersonFactory(first_name="Чернов", status=Status.DRAFT)
        PersonFactory(first_name="Скрыт", status=Status.HIDDEN)
        PersonFactory(first_name="Отклонён", status=Status.REJECTED)
        deleted = published_person(first_name="Удалён")
        deleted.soft_delete(reason="тест")
        canon = published_person(first_name="Канон")
        merged = published_person(first_name="Слит")
        merged.merge_into(canon, reason="тест")

        html = client.get(reverse("catalog:person_list")).content.decode()

        assert "Чернов" not in html
        assert "Скрыт" not in html
        assert "Отклонён" not in html
        assert "Удалён" not in html
        assert "Слит" not in html

    def test_first_name_only_hides_last_name(self, client):
        published_person(
            first_name="Алексей",
            last_name="Скрытая",
            name_visibility=NameVisibility.FIRST_NAME_ONLY,
        )

        html = client.get(reverse("catalog:person_list")).content.decode()

        assert "Алексей С." in html
        assert "Скрытая" not in html

    def test_hidden_person_uses_neutral_name(self, client):
        published_person(
            first_name="Секрет",
            last_name="Секретов",
            name_visibility=NameVisibility.HIDDEN,
        )

        html = client.get(reverse("catalog:person_list")).content.decode()

        assert "Имя не указано" in html
        assert "Секрет" not in html

    def test_pagination_splits_long_list(self, client):
        for index in range(PERSON_PAGE_SIZE + 1):
            published_person(first_name=f"Человек{index:03d}")

        first = client.get(reverse("catalog:person_list"))
        second = client.get(reverse("catalog:person_list"), {"page": 2})

        assert len(first.context["page_obj"]) == PERSON_PAGE_SIZE
        assert len(second.context["page_obj"]) == 1

    @pytest.mark.parametrize("value", ["abc", "0", "-1", "999"])
    def test_broken_page_number_does_not_crash(self, client, value):
        published_person()

        response = client.get(reverse("catalog:person_list"), {"page": value})

        assert response.status_code == 200

    def test_empty_state(self, client):
        html = client.get(reverse("catalog:person_list")).content.decode()

        assert "В архиве пока нет людей" in html

    def test_create_button_is_for_authenticated_only(self, client, user):
        url = reverse("catalog:person_create")

        anonymous = client.get(reverse("catalog:person_list")).content.decode()
        client.force_login(user)
        logged_in = client.get(reverse("catalog:person_list")).content.decode()

        assert url not in anonymous
        assert url in logged_in
        assert "Завести человека" in logged_in

    def test_meta_and_breadcrumbs(self, client):
        html = client.get(reverse("catalog:person_list")).content.decode()

        assert "<title>Люди" in html
        assert '<link rel="canonical" href="http://testserver/people/">' in html
        assert "noindex" not in html
        assert re.search(r'href="/"[^>]*>Главная', html) or "Главная" in html

    def test_people_url_is_not_captured_by_person_detail(self, client):
        response = client.get("/people/")

        assert response.status_code == 200
        assert response.resolver_match.url_name == "person_list"


class TestPeopleEntryPoints:
    def test_static_sitemap_lists_people(self, client):
        html = client.get("/sitemap-pages.xml").content.decode()

        assert "http://sportmemo.ru/people/" in html

    def test_links_on_home_page(self, client):
        html = client.get(reverse("core:home")).content.decode()

        assert reverse("catalog:person_list") in html
        assert "Люди" in html

    def test_navbar_links_are_unchanged(self, client):
        html = client.get(reverse("core:home")).content.decode()

        for name in ("catalog:team_list", "catalog:event_list", "core:year_list"):
            assert reverse(name) in html

    def test_footer_links_people(self, client):
        url = reverse("catalog:person_list")
        html = client.get(reverse("core:home")).content.decode()

        assert f'href="{url}"' in html


class TestPersonCardPhotoCount:
    def test_card_shows_visible_photo_count(self, client):
        person = published_person()
        PhotoFactory().photo_persons.create(person=person)
        PhotoFactory().photo_persons.create(person=person)
        PhotoFactory(status=Status.DRAFT).photo_persons.create(person=person)

        html = client.get(reverse("catalog:person_list")).content.decode()

        assert "2 фото" in html

    def test_card_without_photos_says_so(self, client):
        published_person()

        html = client.get(reverse("catalog:person_list")).content.decode()

        assert "Пока нет снимков" in html


class TestPersonCardAvatar:
    def test_full_name_shows_initials(self, client):
        published_person(first_name="Алексей", last_name="Громов")

        html = client.get(reverse("catalog:person_list")).content.decode()

        assert "person-avatar--initials" in html
        assert ">АГ<" in html
        assert "person-avatar--tone-" in html

    def test_first_name_only_shows_last_name_initial_only(self, client):
        published_person(
            first_name="Алексей",
            last_name="Скрытая",
            name_visibility=NameVisibility.FIRST_NAME_ONLY,
        )

        html = client.get(reverse("catalog:person_list")).content.decode()

        assert ">АС<" in html
        assert "Скрытая" not in html

    def test_hidden_person_uses_icon(self, client):
        published_person(
            first_name="Секрет",
            last_name="Секретов",
            name_visibility=NameVisibility.HIDDEN,
        )

        html = client.get(reverse("catalog:person_list")).content.decode()

        assert "person-avatar--icon" in html
        assert "person-avatar--initials" not in html


class TestPersonCardImages:
    def test_card_shows_avatar_preview(self, client):
        person = PersonFactory(status=Status.PUBLISHED)
        person.avatar = PhotoFactory()
        person.avatar_preview = make_image_file("avatar.jpg")
        person.save()

        html = client.get(reverse("catalog:person_list")).content.decode()

        assert person.avatar_preview.url in html

    def test_card_shows_first_photo_without_preview(self, client):
        person = PersonFactory(status=Status.PUBLISHED)
        photo = PhotoFactory()
        photo.photo_persons.create(person=person)

        html = client.get(reverse("catalog:person_list")).content.decode()

        assert photo.thumbnail.url in html

    def test_card_without_photo_has_no_image(self, client):
        PersonFactory(status=Status.PUBLISHED)

        html = client.get(reverse("catalog:person_list")).content.decode()

        assert "entity-card__photo" not in html

    def test_queries_do_not_grow_with_page_size(self, client):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        def count_queries():
            with CaptureQueriesContext(connection) as ctx:
                response = client.get(reverse("catalog:person_list"))
            assert response.status_code == 200
            return len(ctx)

        first = PersonFactory(status=Status.PUBLISHED)
        PhotoFactory().photo_persons.create(person=first)
        # Прогрев: первый запрос загружает ContentType и прочий кеш.
        count_queries()
        small = count_queries()

        for _ in range(12):
            person = PersonFactory(status=Status.PUBLISHED)
            PhotoFactory().photo_persons.create(person=person)

        assert count_queries() == small
