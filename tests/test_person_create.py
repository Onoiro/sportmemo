"""Тесты создания человека из списка людей, без снимка."""

import pytest
from django.urls import reverse

from apps.catalog.models import NameKind, NameVisibility, Person, PersonName
from apps.core.models import Status
from apps.photos.contributions import DAILY_PEOPLE_LIMIT
from tests.factories import PersonFactory, UserFactory

pytestmark = pytest.mark.django_db

NEW_URL = "/people/new/"
LIST_URL = "/people/"
LOGIN_URL = "/accounts/login/"


def _post_data(**overrides):
    data = {
        "first_name": "Пётр",
        "last_name": "Сидоров",
        "middle_name": "",
        "birth_year": "",
        "name_visibility": NameVisibility.FULL,
        "alias": "",
    }
    data.update(overrides)
    return data


def _decide_url(pk):
    return reverse("moderation:person_decide", args=[pk])


class TestPersonCreateAccess:
    def test_anonymous_get_goes_to_login(self, client):
        response = client.get(NEW_URL)

        assert response.status_code == 302
        assert response["Location"] == f"{LOGIN_URL}?next={NEW_URL}"

    def test_anonymous_post_goes_to_login(self, client):
        response = client.post(NEW_URL, _post_data())

        assert response.status_code == 302
        assert response["Location"] == f"{LOGIN_URL}?next={NEW_URL}"
        assert not Person.objects.exists()

    def test_new_url_is_not_captured_by_person_detail(self, client, user):
        client.force_login(user)

        response = client.get(NEW_URL)

        assert response.status_code == 200
        assert response.resolver_match.url_name == "person_create"

    def test_form_page_is_noindex(self, client, user):
        client.force_login(user)

        html = client.get(NEW_URL).content.decode()

        assert 'content="noindex, nofollow"' in html


class TestPersonCreateByRegularUser:
    def test_creates_draft_with_first_name_only(self, client, user):
        client.force_login(user)

        response = client.post(NEW_URL, _post_data())

        person = Person.objects.get()
        assert response.status_code == 302
        assert response["Location"] == person.get_absolute_url()
        assert person.status == Status.DRAFT
        assert person.name_visibility == NameVisibility.FIRST_NAME_ONLY
        assert person.created_by == user

    def test_adult_year_opens_full_name(self, client, user):
        client.force_login(user)

        client.post(NEW_URL, _post_data(birth_year="1975"))

        assert Person.objects.get().name_visibility == NameVisibility.FULL

    def test_minor_year_stays_first_name_only(self, client, user):
        client.force_login(user)

        client.post(NEW_URL, _post_data(birth_year="2015"))

        assert Person.objects.get().name_visibility == NameVisibility.FIRST_NAME_ONLY

    def test_forged_full_visibility_does_not_open_last_name(self, client, user):
        client.force_login(user)

        client.post(NEW_URL, _post_data(name_visibility=NameVisibility.FULL))

        assert Person.objects.get().name_visibility == NameVisibility.FIRST_NAME_ONLY

    def test_draft_is_visible_to_author_with_notice(self, client, user):
        client.force_login(user)
        client.post(NEW_URL, _post_data())
        person = Person.objects.get()

        html = client.get(person.get_absolute_url()).content.decode()

        assert "Не опубликовано" in html

    def test_draft_is_hidden_from_strangers(self, client, user, other_user):
        client.force_login(user)
        client.post(NEW_URL, _post_data())
        person = Person.objects.get()

        client.force_login(other_user)
        response = client.get(person.get_absolute_url())

        assert response.status_code == 404


class TestPersonCreatePrivileges:
    def test_trusted_user_publishes_and_chooses_visibility(self, client, trusted_user):
        client.force_login(trusted_user)

        client.post(
            NEW_URL,
            _post_data(name_visibility=NameVisibility.FIRST_NAME_ONLY),
        )

        person = Person.objects.get()
        assert person.status == Status.PUBLISHED
        assert person.name_visibility == NameVisibility.FIRST_NAME_ONLY
        assert person.created_by == trusted_user

    def test_moderator_gets_draft_and_chooses_visibility(self, client, moderator):
        client.force_login(moderator)

        client.post(NEW_URL, _post_data(name_visibility=NameVisibility.FULL))

        person = Person.objects.get()
        assert person.status == Status.DRAFT
        assert person.name_visibility == NameVisibility.FULL

    def test_moderator_cannot_publish_own_draft(self, client, moderator):
        client.force_login(moderator)
        client.post(NEW_URL, _post_data())
        person = Person.objects.get()

        response = client.post(_decide_url(person.pk), {"action": "publish"})

        assert response.status_code == 404
        person.refresh_from_db()
        assert person.status == Status.DRAFT


class TestPersonCreateDuplicates:
    def test_duplicate_requires_confirmation(self, client, user):
        PersonFactory(
            first_name="Пётр",
            last_name="Сидоров",
            status=Status.PUBLISHED,
        )
        client.force_login(user)

        response = client.post(NEW_URL, _post_data())

        assert response.status_code == 200
        assert "уже есть в архиве" in response.content.decode()
        assert Person.objects.count() == 1

    def test_confirmed_duplicate_is_created(self, client, user):
        PersonFactory(
            first_name="Пётр",
            last_name="Сидоров",
            status=Status.PUBLISHED,
        )
        client.force_login(user)

        response = client.post(NEW_URL, _post_data(confirm_duplicate="on"))

        assert response.status_code == 302
        assert Person.objects.count() == 2

    def test_foreign_draft_duplicate_is_shown_without_link(self, client, user):
        draft = PersonFactory(
            first_name="Пётр",
            last_name="Сидоров",
            status=Status.DRAFT,
            created_by=UserFactory(),
        )
        client.force_login(user)

        response = client.post(NEW_URL, _post_data())

        html = response.content.decode()
        assert response.status_code == 200
        assert "Пётр Сидоров" in html
        assert "уже есть в архиве" in html
        assert draft.get_absolute_url() not in html


class TestPersonCreateAlias:
    def test_alias_becomes_alt_spelling_name(self, client, user):
        client.force_login(user)

        client.post(NEW_URL, _post_data(alias="Петя Сидоров"))

        person = Person.objects.get()
        name = PersonName.objects.get(person=person)
        assert name.value == "Петя Сидоров"
        assert name.kind == NameKind.ALT_SPELLING

    def test_alias_equal_to_full_name_is_skipped(self, client, user):
        client.force_login(user)

        client.post(NEW_URL, _post_data(alias="Пётр Сидоров"))

        assert not PersonName.objects.exists()


class TestPersonCreateLimit:
    def test_regular_user_is_stopped_at_limit(self, client, user):
        for index in range(DAILY_PEOPLE_LIMIT):
            PersonFactory(
                first_name=f"Старый{index}",
                last_name="Человек",
                created_by=user,
            )
        client.force_login(user)

        response = client.post(
            NEW_URL,
            _post_data(first_name="Новый", last_name="Человек"),
            follow=True,
        )

        html = response.content.decode()
        assert response.redirect_chain[-1][0] == LIST_URL
        assert "За сутки можно завести не больше" in html
        assert not Person.objects.filter(first_name="Новый").exists()

    def test_trusted_user_is_not_limited(self, client, trusted_user):
        for index in range(DAILY_PEOPLE_LIMIT):
            PersonFactory(
                first_name=f"Старый{index}",
                last_name="Человек",
                created_by=trusted_user,
            )
        client.force_login(trusted_user)

        response = client.post(
            NEW_URL,
            _post_data(first_name="Новый", last_name="Человек"),
        )

        assert response.status_code == 302
        assert Person.objects.filter(first_name="Новый").exists()

    def test_moderator_is_not_limited(self, client, moderator):
        for index in range(DAILY_PEOPLE_LIMIT):
            PersonFactory(
                first_name=f"Старый{index}",
                last_name="Человек",
                created_by=moderator,
            )
        client.force_login(moderator)

        response = client.post(
            NEW_URL,
            _post_data(first_name="Новый", last_name="Человек"),
        )

        assert response.status_code == 302
        assert Person.objects.filter(first_name="Новый").exists()


class TestPersonCreateClaimSelf:
    def test_claim_self_redirects_to_claim_page(self, client, user):
        client.force_login(user)

        response = client.post(NEW_URL, _post_data(claim_self="1"))

        person = Person.objects.get()
        assert response.status_code == 302
        assert response["Location"] == reverse(
            "catalog:person_claim", args=[person.slug]
        )

    def test_claim_self_without_right_redirects_to_person(self, client, user):
        user.person = PersonFactory(status=Status.PUBLISHED)
        user.save(update_fields=["person"])
        client.force_login(user)

        response = client.post(NEW_URL, _post_data(claim_self="1"))

        person = Person.objects.exclude(pk=user.person_id).get()
        assert response.status_code == 302
        assert response["Location"] == person.get_absolute_url()
