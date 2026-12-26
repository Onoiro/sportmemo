"""Тесты правил правки и дополнения сведений о человеке.

Проверяется один модуль `apps/catalog/person_rules.py` и узкое право на
отметку фото: страницы шагов 5–8 будут брать ответ отсюда, поэтому «кто
вправе» и «что пусто» должно значить одно и то же во всех точках.
"""

from urllib.parse import parse_qs, urlsplit

import pytest
from django.contrib.contenttypes.models import ContentType
from django.core import mail
from django.http import Http404
from django.test import RequestFactory
from django.urls import reverse
from django.utils import timezone

from apps.accounts.services import anonymize_user
from apps.catalog.models import NameVisibility, Role
from apps.catalog.person_rules import (
    MISSING_KEYS,
    can_change_visibility,
    can_contribute_person,
    can_edit_person,
    can_set_avatar,
    contribute_fields,
    filled_items,
    get_contributable_person_or_404,
    get_editable_person_or_404,
    is_person_incomplete,
    is_person_owner,
    person_missing_items,
)
from apps.comments.models import Comment
from apps.core.models import Status
from apps.moderation.models import Report, ReportReason, ReportStatus
from apps.moderation.reports import author_addressed_q, is_author_addressed
from apps.photos.services import can_edit_photo_person
from tests.factories import (
    ModeratorFactory,
    PersonFactory,
    PersonNameFactory,
    PhotoFactory,
    PhotoPersonFactory,
    ReportFactory,
    TeamFactory,
    TeamMembershipFactory,
    UserFactory,
)
from tests.utils import membership_formset_data

pytestmark = pytest.mark.django_db


def make_request(user=None):
    request = RequestFactory().get("/")
    request.user = user
    return request


def full_person(**overrides):
    """Человек с полной видимостью и пустой фамилией."""
    data = {"last_name": "", "birth_year": None, "created_by": UserFactory()}
    data.update(overrides)
    return PersonFactory(**data)


def make_owner(person):
    """Пользователь, связанный с человеком связью «это я»."""
    owner = UserFactory()
    owner.person = person
    owner.save(update_fields=["person"])
    return owner


class TestIsPersonOwner:
    def test_anonymous_is_not_owner(self):
        person = full_person()
        assert not is_person_owner(None, person)

    def test_user_without_person_is_not_owner(self):
        person = full_person()
        assert not is_person_owner(UserFactory(), person)

    def test_linked_user_is_owner(self):
        person = full_person()
        owner = make_owner(person)
        assert is_person_owner(owner, person)

    def test_owner_of_other_person_is_not_owner(self):
        person = full_person()
        other = full_person()
        owner = make_owner(other)
        assert not is_person_owner(owner, person)


class TestCanEditPerson:
    def test_anonymous_cannot_edit(self):
        person = full_person()
        assert not can_edit_person(None, person)

    def test_stranger_cannot_edit(self):
        person = full_person()
        assert not can_edit_person(UserFactory(), person)

    def test_author_can_edit_draft(self):
        author = UserFactory()
        person = full_person(created_by=author)
        assert can_edit_person(author, person)

    def test_moderator_can_edit_any_person(self):
        person = full_person()
        assert can_edit_person(ModeratorFactory(), person)

    def test_owner_can_edit_draft_and_published(self):
        draft = full_person()
        published = full_person(status=Status.PUBLISHED)
        assert can_edit_person(make_owner(draft), draft)
        assert can_edit_person(make_owner(published), published)

    def test_owner_cannot_edit_other_person(self):
        own = full_person()
        other = full_person(status=Status.PUBLISHED)
        assert not can_edit_person(make_owner(own), other)

    def test_trusted_can_edit_only_published(self):
        trusted = UserFactory(is_trusted=True)
        assert not can_edit_person(trusted, full_person())
        assert can_edit_person(trusted, full_person(status=Status.PUBLISHED))

    def test_trusted_cannot_edit_published_with_live_owner(self):
        trusted = UserFactory(is_trusted=True)
        person = full_person(status=Status.PUBLISHED)
        make_owner(person)

        assert not can_edit_person(trusted, person)

    def test_trusted_edits_published_with_inactive_owner(self):
        trusted = UserFactory(is_trusted=True)
        person = full_person(status=Status.PUBLISHED)
        owner = make_owner(person)
        owner.is_active = False
        owner.save(update_fields=["is_active"])

        assert can_edit_person(trusted, person)

    def test_trusted_edits_published_with_anonymized_owner(self):
        trusted = UserFactory(is_trusted=True)
        person = full_person(status=Status.PUBLISHED)
        owner = make_owner(person)
        anonymize_user(owner)

        assert can_edit_person(trusted, person)

    def test_owner_is_not_moderator(self):
        person = full_person()
        owner = make_owner(person)
        assert not can_change_visibility(owner, person)
        assert not can_edit_person(owner, full_person(status=Status.PUBLISHED))


class TestCanContributePerson:
    def test_anonymous_cannot_contribute(self):
        person = full_person(status=Status.PUBLISHED)
        assert not can_contribute_person(None, person)

    def test_stranger_can_contribute_published(self):
        person = full_person(status=Status.PUBLISHED)
        assert can_contribute_person(UserFactory(), person)

    def test_stranger_cannot_contribute_draft(self):
        person = full_person()
        assert not can_contribute_person(UserFactory(), person)

    def test_author_and_moderator_contribute_draft(self):
        author = UserFactory()
        person = full_person(created_by=author)
        assert can_contribute_person(author, person)
        assert can_contribute_person(ModeratorFactory(), person)

    def test_owner_contributes_own_draft(self):
        person = full_person()
        assert can_contribute_person(make_owner(person), person)

    def test_trusted_contributes_published_with_live_owner(self):
        person = full_person(status=Status.PUBLISHED)
        make_owner(person)
        assert can_contribute_person(UserFactory(is_trusted=True), person)


class TestCanChangeVisibility:
    def test_only_moderator_changes_visibility(self):
        author = UserFactory()
        person = full_person(created_by=author)
        assert not can_change_visibility(author, person)
        assert not can_change_visibility(UserFactory(is_trusted=True), person)
        assert not can_change_visibility(make_owner(person), person)
        assert can_change_visibility(ModeratorFactory(), person)


class TestCanSetAvatar:
    def test_author_and_moderator_can_set_avatar(self):
        author = UserFactory()
        person = full_person(created_by=author)
        assert can_set_avatar(author, person)
        assert can_set_avatar(ModeratorFactory(), person)

    def test_trusted_sets_avatar_only_on_published(self):
        trusted = UserFactory(is_trusted=True)
        draft = full_person()
        published = full_person(status=Status.PUBLISHED)
        assert not can_set_avatar(trusted, draft)
        assert can_set_avatar(trusted, published)

    def test_trusted_cannot_set_avatar_with_live_owner(self):
        trusted = UserFactory(is_trusted=True)
        person = full_person(status=Status.PUBLISHED)
        make_owner(person)
        assert not can_set_avatar(trusted, person)

    def test_trusted_sets_avatar_with_inactive_owner(self):
        trusted = UserFactory(is_trusted=True)
        person = full_person(status=Status.PUBLISHED)
        owner = make_owner(person)
        owner.is_active = False
        owner.save(update_fields=["is_active"])
        assert can_set_avatar(trusted, person)

    def test_owner_can_set_avatar(self):
        person = full_person()
        assert can_set_avatar(make_owner(person), person)

    def test_stranger_cannot_set_avatar(self):
        person = full_person(status=Status.PUBLISHED)
        assert not can_set_avatar(UserFactory(), person)


class TestCanEditPhotoPerson:
    def test_added_by_can_edit_mark(self):
        user = UserFactory()
        link = PhotoPersonFactory(added_by=user)
        assert can_edit_photo_person(user, link)

    def test_photo_author_and_moderator_can_edit_mark(self):
        author = UserFactory()
        link = PhotoPersonFactory(photo=PhotoFactory(uploaded_by=author))
        assert can_edit_photo_person(author, link)
        assert can_edit_photo_person(ModeratorFactory(), link)

    def test_trusted_edits_mark_only_on_published_photo(self):
        trusted = UserFactory(is_trusted=True)
        draft = PhotoPersonFactory(photo=PhotoFactory(status=Status.DRAFT))
        published = PhotoPersonFactory(photo=PhotoFactory(status=Status.PUBLISHED))
        assert not can_edit_photo_person(trusted, draft)
        assert can_edit_photo_person(trusted, published)

    def test_stranger_and_anonymous_cannot_edit_mark(self):
        link = PhotoPersonFactory()
        assert not can_edit_photo_person(UserFactory(), link)
        assert not can_edit_photo_person(None, link)


class TestPersonMissingItems:
    def test_empty_person_lists_everything(self):
        person = full_person()
        keys = [item.key for item in person_missing_items(person)]
        assert keys == list(MISSING_KEYS)
        assert is_person_incomplete(person)

    def test_first_name_only_hides_name_and_birth_year(self):
        person = full_person(name_visibility=NameVisibility.FIRST_NAME_ONLY)
        keys = [item.key for item in person_missing_items(person)]
        assert "last_name" not in keys
        assert "birth_year" not in keys
        assert "teams" in keys

    def test_filled_person_is_complete(self):
        person = PersonFactory(birth_year=1971)
        TeamMembershipFactory(person=person)
        PersonNameFactory(person=person)
        PhotoPersonFactory(person=person, photo=PhotoFactory(status=Status.PUBLISHED))
        assert person_missing_items(person) == []
        assert not is_person_incomplete(person)

    def test_team_on_photo_closes_teams_item(self):
        """Команда со снимка уже есть в карточке: просить её не надо."""
        person = full_person(birth_year=1971, last_name="Петров")
        PersonNameFactory(person=person)
        photo = PhotoFactory(status=Status.PUBLISHED, team=TeamFactory())
        PhotoPersonFactory(person=person, photo=photo)

        keys = [item.key for item in person_missing_items(person)]

        assert "teams" not in keys

    def test_draft_photo_does_not_close_teams_item(self):
        person = full_person(birth_year=1971, last_name="Петров")
        PersonNameFactory(person=person)
        photo = PhotoFactory(status=Status.DRAFT, team=TeamFactory())
        PhotoPersonFactory(person=person, photo=photo)

        keys = [item.key for item in person_missing_items(person)]

        assert "teams" in keys


class TestContributeFields:
    def test_full_person_with_empty_fields_gets_all(self):
        person = full_person()
        assert contribute_fields(person) == [
            "last_name",
            "middle_name",
            "birth_year",
        ]

    def test_filled_fields_are_not_offered(self):
        person = full_person(last_name="Петров", birth_year=1971)
        assert contribute_fields(person) == ["middle_name"]

    def test_first_name_only_gets_no_fields(self):
        person = full_person(name_visibility=NameVisibility.FIRST_NAME_ONLY)
        assert contribute_fields(person) == []


class TestFilledItems:
    def test_filled_fields_are_listed_with_labels(self):
        person = full_person(last_name="Петров", birth_year=1971)
        items = filled_items(person)
        assert [(item.key, item.label, item.value) for item in items] == [
            ("last_name", "Фамилия", "Петров"),
            ("birth_year", "Год рождения", "1971"),
        ]

    def test_empty_person_has_no_filled_items(self):
        assert filled_items(full_person()) == []

    def test_first_name_only_hides_private_fields(self):
        person = full_person(
            last_name="Петров",
            middle_name="Петрович",
            birth_year=1971,
            name_visibility=NameVisibility.FIRST_NAME_ONLY,
        )
        assert filled_items(person) == []

    def test_hidden_name_hides_private_fields(self):
        person = full_person(
            last_name="Петров", birth_year=1971, name_visibility=NameVisibility.HIDDEN
        )
        assert filled_items(person) == []


class TestGetEditablePersonOr404:
    def test_author_gets_person(self):
        author = UserFactory()
        person = full_person(created_by=author)
        found = get_editable_person_or_404(make_request(author), person.slug)
        assert found.pk == person.pk

    def test_owner_gets_person(self):
        person = full_person()
        owner = make_owner(person)
        found = get_editable_person_or_404(make_request(owner), person.slug)
        assert found.pk == person.pk

    def test_trusted_gets_only_published(self):
        trusted = UserFactory(is_trusted=True)
        draft = full_person()
        published = full_person(status=Status.PUBLISHED)
        with pytest.raises(Http404):
            get_editable_person_or_404(make_request(trusted), draft.slug)
        found = get_editable_person_or_404(make_request(trusted), published.slug)
        assert found.pk == published.pk

    def test_stranger_gets_404(self):
        person = full_person(status=Status.PUBLISHED)
        with pytest.raises(Http404):
            get_editable_person_or_404(make_request(UserFactory()), person.slug)

    def test_deleted_person_is_404_even_for_author(self):
        author = UserFactory()
        person = full_person(created_by=author, deleted_at=timezone.now())
        with pytest.raises(Http404):
            get_editable_person_or_404(make_request(author), person.slug)

    def test_missing_slug_is_404(self):
        with pytest.raises(Http404):
            get_editable_person_or_404(make_request(UserFactory()), "no-such-person")


class TestGetContributablePersonOr404:
    def test_owner_gets_own_draft(self):
        person = full_person()
        owner = make_owner(person)
        found = get_contributable_person_or_404(make_request(owner), person.slug)
        assert found.pk == person.pk

    def test_trusted_does_not_open_draft(self):
        trusted = UserFactory(is_trusted=True)
        person = full_person()
        with pytest.raises(Http404):
            get_contributable_person_or_404(make_request(trusted), person.slug)

    def test_stranger_gets_published_person(self):
        person = full_person(status=Status.PUBLISHED)
        found = get_contributable_person_or_404(
            make_request(UserFactory()), person.slug
        )
        assert found.pk == person.pk

    def test_deleted_person_is_404(self):
        person = full_person(status=Status.PUBLISHED, deleted_at=timezone.now())
        with pytest.raises(Http404):
            get_contributable_person_or_404(make_request(UserFactory()), person.slug)

    def test_merged_person_is_404(self):
        target = full_person(status=Status.PUBLISHED)
        person = full_person(status=Status.PUBLISHED)
        person.merge_into(target)
        with pytest.raises(Http404):
            get_contributable_person_or_404(make_request(UserFactory()), person.slug)


class TestDisplayNameRefresh:
    def test_adding_last_name_updates_display_name(self):
        person = PersonFactory(last_name="", display_name="Иван", first_name="Иван")
        assert person.display_name == "Иван"

        person.last_name = "Смирнов"
        person.save()

        person.refresh_from_db()
        assert person.display_name == "Иван Смирнов"
        assert person.public_name == "Иван Смирнов"

    def test_manual_display_name_is_kept(self):
        person = PersonFactory(last_name="", first_name="Иван")
        person.display_name = "Ваня"
        person.save()

        person.last_name = "Смирнов"
        person.save()

        person.refresh_from_db()
        assert person.display_name == "Ваня"

    def test_middle_name_change_is_reflected(self):
        person = PersonFactory(first_name="Иван", middle_name="", last_name="Смирнов")
        assert person.display_name == "Иван Смирнов"

        person.middle_name = "Петрович"
        person.save(update_fields=["middle_name"])

        person.refresh_from_db()
        assert person.display_name == "Иван Петрович Смирнов"

    def test_display_name_is_truncated_to_field_length(self):
        person = PersonFactory(last_name="", first_name="А" * 100)
        person.middle_name = "Б" * 100
        person.last_name = "В" * 100

        person.save()

        assert len(person.display_name) == 200


def published_person(**overrides):
    """Опубликованный человек: комментарии и жалобы доступны всем."""
    data = {"status": Status.PUBLISHED}
    data.update(overrides)
    return PersonFactory(**data)


def add_comment(client, target_obj, key="person", text="Это он и есть"):
    return client.post(
        reverse("comments:add"),
        {"target": key, "object_id": target_obj.pk, "text": text},
    )


def add_report(client, target_obj, key="person", **overrides):
    data = {
        "target": key,
        "object_id": target_obj.pk,
        "reason": ReportReason.WRONG_DATA,
        "comment": "Год рождения указан неверно.",
    }
    data.update(overrides)
    return client.post(reverse("moderation:report_add"), data)


class TestPersonComments:
    """Комментарии к человеку: цель добавлена в белый список."""

    def test_comment_is_attached_to_person(self, client):
        person = published_person()
        author = UserFactory()
        client.force_login(author)

        add_comment(client, person)

        comment = Comment.objects.get()
        assert comment.author == author
        assert comment.content_type == ContentType.objects.get_for_model(person)
        assert comment.object_id == person.pk
        assert comment.status == Status.PUBLISHED

    def test_person_page_shows_comment(self, client):
        person = published_person()
        client.force_login(UserFactory())

        add_comment(client, person, text="Играл в «Соколах»")
        response = client.get(person.get_absolute_url())

        assert "Играл в «Соколах»" in response.content.decode()

    def test_anonymous_cannot_comment(self, client):
        person = published_person()

        response = add_comment(client, person)

        assert response.status_code == 302
        assert "/accounts/login/" in response["Location"]
        assert not Comment.objects.exists()

    def test_stranger_cannot_comment_on_draft(self, client):
        person = PersonFactory(status=Status.DRAFT)
        client.force_login(UserFactory())

        response = add_comment(client, person)

        assert response.status_code == 404
        assert not Comment.objects.exists()

    def test_author_comments_on_own_draft(self, client):
        author = UserFactory()
        person = PersonFactory(status=Status.DRAFT, created_by=author)
        client.force_login(author)

        add_comment(client, person)

        assert Comment.objects.filter(object_id=person.pk).exists()


class TestPersonReports:
    """Жалобы на человека: та же страница, цель — человек."""

    def test_report_is_created(self, client):
        person = published_person()
        client.force_login(UserFactory())

        response = add_report(client, person)

        report = Report.objects.get()
        assert report.content_type == ContentType.objects.get_for_model(person)
        assert report.object_id == person.pk
        # У человека нет вида спорта: жалоба видна всем модераторам.
        assert report.sport is None
        assert response.status_code == 302

    def test_anonymous_report_is_created(self, client):
        person = published_person()

        add_report(client, person, reason=ReportReason.COPYRIGHT)

        report = Report.objects.get()
        assert report.reporter is None
        assert report.reason == ReportReason.COPYRIGHT

    def test_correction_goes_to_the_author(self, client):
        author = UserFactory()
        person = published_person(created_by=author)
        client.force_login(UserFactory())

        add_report(client, person)

        report = Report.objects.get()
        assert is_author_addressed(report)
        # SQL-копия правила согласна с Python-версией: иначе уточнение
        # висело бы у модератора, но никогда не эскалировалось.
        assert Report.objects.filter(author_addressed_q()).filter(pk=report.pk).exists()
        assert [message.to for message in mail.outbox] == [[author.email]]

    def test_anonymous_correction_is_not_addressed_to_author(self, client):
        author = UserFactory()
        person = published_person(created_by=author)

        add_report(client, person)

        report = Report.objects.get()
        assert not is_author_addressed(report)
        assert not Report.objects.filter(author_addressed_q()).exists()

    def test_copyright_goes_to_moderators(self, client):
        person = published_person(created_by=UserFactory())
        client.force_login(UserFactory())

        add_report(client, person, reason=ReportReason.COPYRIGHT)

        assert not is_author_addressed(Report.objects.get())

    def test_report_page_hides_hidden_last_name(self, client):
        person = published_person(
            first_name="Иван",
            last_name="Смирнов",
            name_visibility=NameVisibility.FIRST_NAME_ONLY,
        )

        response = client.get(
            reverse("moderation:report_add"),
            {"target": "person", "object_id": person.pk},
        )

        page = response.content.decode()
        assert response.status_code == 200
        assert "Иван" in page
        assert "Смирнов" not in page


def edit_data(person, **overrides):
    """Данные полной правки: все поля, кроме видимости имени."""
    data = {
        "first_name": person.first_name,
        "last_name": person.last_name,
        "middle_name": person.middle_name,
        "birth_year": person.birth_year or "",
        "death_year": person.death_year or "",
        "bio": person.bio,
    }
    data.update(overrides)
    return data


def edit_post_data(person, *, other_names="", memberships=None, **overrides):
    """Данные единой формы: основное, имена и формсет карьеры."""
    data = edit_data(person, **overrides)
    data["other_names"] = other_names
    data.update(membership_formset_data(memberships))
    return data


class TestPersonEditPage:
    """Единая страница `/people/<slug>/edit/`: права, поля, одна кнопка."""

    def test_author_opens_edit_page(self, client):
        author = UserFactory()
        person = full_person(created_by=author)
        client.force_login(author)

        response = client.get(reverse("catalog:person_update", args=[person.slug]))

        assert response.status_code == 200
        assert "first_name" in response.context["form"].fields
        assert "formset" in response.context
        assert "names_form" in response.context

    def test_moderator_opens_edit_page(self, client):
        person = full_person()
        client.force_login(ModeratorFactory())

        response = client.get(reverse("catalog:person_update", args=[person.slug]))

        assert response.status_code == 200

    def test_stranger_gets_404(self, client):
        person = full_person(status=Status.DRAFT)
        client.force_login(UserFactory())

        response = client.get(reverse("catalog:person_update", args=[person.slug]))

        assert response.status_code == 404

    def test_anonymous_is_redirected_to_login(self, client):
        person = full_person(status=Status.PUBLISHED)

        response = client.get(reverse("catalog:person_update", args=[person.slug]))

        assert response.status_code == 302
        assert "/accounts/login/" in response["Location"]

    def test_page_is_not_cached(self, client):
        author = UserFactory()
        person = full_person(created_by=author)
        client.force_login(author)

        response = client.get(reverse("catalog:person_update", args=[person.slug]))

        assert "no-cache" in response["Cache-Control"]

    def test_save_updates_fields_and_redirects(self, client):
        author = UserFactory()
        person = full_person(created_by=author, last_name="", bio="")
        client.force_login(author)

        response = client.post(
            reverse("catalog:person_update", args=[person.slug]),
            edit_post_data(person, last_name="Смирнов", bio="Играл за «Соколов»."),
        )

        assert response.status_code == 302
        assert response["Location"] == person.get_absolute_url()
        person.refresh_from_db()
        assert person.last_name == "Смирнов"
        # Фамилия, добавленная позже, должна появиться на сайте без правки
        # админки: `display_name` пересчитывает сама модель.
        assert person.public_name.endswith("Смирнов")

    def test_one_post_saves_main_career_names_and_bio(self, client):
        author = UserFactory()
        person = full_person(created_by=author, bio="")
        team = TeamFactory(status=Status.PUBLISHED)
        client.force_login(author)

        data = edit_post_data(
            person,
            bio="Играл за «Соколов».",
            other_names="Ваня, Петя",
            memberships=[
                {
                    "team_name": team.full_name,
                    "team_id": team.pk,
                    "year_from": 1994,
                    "year_to": 1995,
                    "role": Role.PLAYER,
                    "position_choice": "pitcher",
                }
            ],
        )
        response = client.post(
            reverse("catalog:person_update", args=[person.slug]), data
        )

        assert response.status_code == 302
        person.refresh_from_db()
        assert person.bio == "Играл за «Соколов»."
        assert sorted(person.names.values_list("value", flat=True)) == ["Ваня", "Петя"]
        membership = person.memberships.get()
        assert membership.team == team
        assert membership.year_from == 1994
        assert membership.position == "pitcher"

    def test_two_checked_positions_are_saved(self, client):
        author = UserFactory()
        person = full_person(created_by=author)
        team = TeamFactory(status=Status.PUBLISHED)
        client.force_login(author)

        data = edit_post_data(
            person,
            memberships=[
                {
                    "team_name": team.full_name,
                    "team_id": team.pk,
                    "year_from": 1994,
                    "year_to": 1995,
                    "role": Role.PLAYER,
                    "position_choice": ["3rd base", "pitcher"],
                }
            ],
        )
        response = client.post(
            reverse("catalog:person_update", args=[person.slug]), data
        )

        assert response.status_code == 302
        membership = person.memberships.get()
        assert membership.position == "pitcher, 3rd base"

    def test_page_has_no_empty_career_rows(self, client):
        author = UserFactory()
        person = full_person(created_by=author)
        client.force_login(author)

        response = client.get(reverse("catalog:person_update", args=[person.slug]))

        assert response.context["formset"].extra_forms == []

    def test_blank_career_rows_do_not_block_other_changes(self, client):
        """Пустые строки карьеры не мешают сохранить, например, имена."""
        author = UserFactory()
        person = full_person(created_by=author)
        client.force_login(author)

        data = edit_post_data(
            person,
            other_names="Ваня",
            memberships=[
                {"role": "", "position_choice": "", "position_other": ""},
                {"role": "", "position_choice": "", "position_other": ""},
            ],
        )
        response = client.post(
            reverse("catalog:person_update", args=[person.slug]), data
        )

        assert response.status_code == 302
        assert person.names.filter(value="Ваня").exists()
        assert not person.memberships.exists()

    def test_add_row_button_adds_row_without_js(self, client):
        author = UserFactory()
        person = full_person(created_by=author)
        client.force_login(author)

        data = edit_post_data(person, other_names="Ваня")
        data["add_membership_row"] = "1"
        response = client.post(
            reverse("catalog:person_update", args=[person.slug]), data
        )

        assert response.status_code == 200
        assert len(response.context["formset"].forms) == 1
        assert response.context["error_summary"] == []
        assert "Ваня" in response.content.decode()

    def test_photo_career_facts_are_shown_in_form(self, client):
        """Факты со снимков видны в форме: публичная «Карьера» их берёт."""
        author = UserFactory()
        person = full_person(created_by=author)
        team = TeamFactory(status=Status.PUBLISHED, name="Москвич")
        photo = PhotoFactory(team=team, year=2015)
        PhotoPersonFactory(photo=photo, person=person)
        client.force_login(author)

        response = client.get(reverse("catalog:person_update", args=[person.slug]))

        page = response.content.decode()
        assert "По снимкам архива" in page
        assert "Москвич" in page
        assert "2015" in page

    def test_error_in_one_part_saves_nothing(self, client):
        author = UserFactory()
        person = full_person(created_by=author, last_name="Смирнов", bio="")
        client.force_login(author)

        data = edit_post_data(
            person,
            last_name="Петров",
            bio="Новый текст.",
            other_names="Ваня",
            memberships=[{"team_name": "Неизвестные", "role": Role.PLAYER}],
        )
        response = client.post(
            reverse("catalog:person_update", args=[person.slug]), data
        )

        assert response.status_code == 400
        person.refresh_from_db()
        assert person.last_name == "Смирнов"
        assert person.bio == ""
        assert not person.names.exists()
        assert not person.memberships.exists()
        page = response.content.decode()
        assert "Проверьте ошибки в форме" in page
        assert "Не удалось найти" in page

    def test_next_field_returns_to_source(self, client):
        author = UserFactory()
        person = full_person(created_by=author)
        client.force_login(author)

        response = client.post(
            reverse("catalog:person_update", args=[person.slug]),
            edit_post_data(person, next="/moderation/people/"),
        )

        assert response.status_code == 302
        assert response["Location"] == "/moderation/people/"

    def test_author_does_not_change_visibility(self, client):
        author = UserFactory()
        person = full_person(created_by=author)
        client.force_login(author)

        response = client.get(reverse("catalog:person_update", args=[person.slug]))
        assert "name_visibility" not in response.context["form"].fields

        client.post(
            reverse("catalog:person_update", args=[person.slug]),
            edit_post_data(person, name_visibility=NameVisibility.FIRST_NAME_ONLY),
        )

        person.refresh_from_db()
        assert person.name_visibility == NameVisibility.FULL

    def test_moderator_changes_visibility(self, client):
        person = full_person()
        client.force_login(ModeratorFactory())

        response = client.get(reverse("catalog:person_update", args=[person.slug]))
        assert "name_visibility" in response.context["form"].fields

        client.post(
            reverse("catalog:person_update", args=[person.slug]),
            edit_post_data(person, name_visibility=NameVisibility.FIRST_NAME_ONLY),
        )

        person.refresh_from_db()
        assert person.name_visibility == NameVisibility.FIRST_NAME_ONLY

    def test_visibility_field_lives_in_names_section(self, client):
        """«Видимость имени» стоит в «Других именах», а не в «Основном»."""
        person = full_person()
        client.force_login(ModeratorFactory())

        page = client.get(
            reverse("catalog:person_update", args=[person.slug])
        ).content.decode()

        main_part, rest = page.split('id="person-teams"', 1)
        assert 'name="name_visibility"' not in main_part
        names_part = rest.split('id="person-names"', 1)[1]
        assert 'name="name_visibility"' in names_part
        assert names_part.index('name="other_names"') < names_part.index(
            'name="name_visibility"'
        )

    def test_death_year_before_birth_year_is_rejected(self, client):
        author = UserFactory()
        person = full_person(created_by=author, birth_year=1971)
        client.force_login(author)

        response = client.post(
            reverse("catalog:person_update", args=[person.slug]),
            edit_post_data(person, death_year=1960),
        )

        assert response.status_code == 400
        person.refresh_from_db()
        assert person.death_year is None
        assert "Год смерти" in response.content.decode()

    def test_save_closes_author_correction(self, client):
        author = UserFactory()
        person = published_person(created_by=author)
        report = ReportFactory(
            content_type=ContentType.objects.get_for_model(person),
            object_id=person.pk,
            reason=ReportReason.WRONG_DATA,
        )
        client.force_login(author)

        client.post(
            reverse("catalog:person_update", args=[person.slug]),
            edit_post_data(person, birth_year=1971),
        )

        report.refresh_from_db()
        assert report.status == ReportStatus.RESOLVED

    def test_template_has_one_save_button_and_no_nested_forms(self, client):
        author = UserFactory()
        person = full_person(created_by=author)
        client.force_login(author)

        response = client.get(reverse("catalog:person_update", args=[person.slug]))
        page = response.content.decode()

        assert page.count('<button class="btn btn-primary" type="submit">') == 1
        assert page.count('<form class="person-form"') == 1
        # У секций нет своих форм: старых адресов действий в разметке нет.
        assert "/names/add/" not in page
        assert "/teams/add/" not in page

    def test_owner_gets_first_person_bio_labels(self, client):
        person = full_person()
        owner = make_owner(person)
        client.force_login(owner)

        response = client.get(reverse("catalog:person_update", args=[person.slug]))

        assert response.status_code == 200
        form = response.context["form"]
        assert response.context["is_owner"] is True
        assert response.context["can_edit"] is True
        assert form.fields["bio"].label == "О себе"
        assert "Расскажите о себе" in str(form.fields["bio"].help_text)
        assert "name_visibility" not in form.fields
        assert "О себе" in response.content.decode()

    def test_owner_saves_full_card(self, client):
        person = full_person(bio="")
        owner = make_owner(person)
        client.force_login(owner)

        response = client.post(
            reverse("catalog:person_update", args=[person.slug]),
            edit_post_data(person, bio="Играл за «Соколов»."),
        )

        assert response.status_code == 302
        person.refresh_from_db()
        assert person.bio == "Играл за «Соколов»."

    def test_owner_does_not_change_visibility(self, client):
        person = full_person()
        owner = make_owner(person)
        client.force_login(owner)

        response = client.get(reverse("catalog:person_update", args=[person.slug]))
        assert "name_visibility" not in response.context["form"].fields

        client.post(
            reverse("catalog:person_update", args=[person.slug]),
            edit_post_data(person, name_visibility=NameVisibility.FIRST_NAME_ONLY),
        )

        person.refresh_from_db()
        assert person.name_visibility == NameVisibility.FULL

    def test_trusted_edits_published_person(self, client):
        person = published_person(bio="")
        trusted = UserFactory(is_trusted=True)
        client.force_login(trusted)

        response = client.get(reverse("catalog:person_update", args=[person.slug]))
        assert response.status_code == 200
        assert response.context["can_edit"] is True

        client.post(
            reverse("catalog:person_update", args=[person.slug]),
            edit_post_data(person, bio="Уточнил биографию."),
        )

        person.refresh_from_db()
        assert person.bio == "Уточнил биографию."

    def test_trusted_gets_404_on_draft(self, client):
        person = full_person(status=Status.DRAFT)
        client.force_login(UserFactory(is_trusted=True))

        response = client.get(reverse("catalog:person_update", args=[person.slug]))

        assert response.status_code == 404


def contribute_data(person, **overrides):
    """Данные дополнения: только поля, которые вкладчик может заполнить."""
    data = {
        "last_name": person.last_name,
        "middle_name": person.middle_name,
        "birth_year": person.birth_year or "",
    }
    data.update(overrides)
    return data


def contribute_post_data(person, **overrides):
    """Данные единой формы для вкладчика: только пустые поля."""
    data = contribute_data(person, **overrides)
    data["other_names"] = data.pop("other_names", "")
    data.update(membership_formset_data())
    return data


class TestPersonContributePage:
    """Вкладчик на единой странице: только пустые поля и «Уже указано»."""

    def test_stranger_opens_page_for_published_person(self, client):
        person = published_person(last_name="", birth_year=None)
        client.force_login(UserFactory())

        response = client.get(reverse("catalog:person_update", args=[person.slug]))

        assert response.status_code == 200
        assert list(response.context["form"].fields) == [
            "last_name",
            "middle_name",
            "birth_year",
        ]
        assert response.context["can_edit"] is False

    def test_anonymous_is_redirected_to_login(self, client):
        person = published_person()

        response = client.get(reverse("catalog:person_update", args=[person.slug]))

        assert response.status_code == 302
        assert "/accounts/login/" in response["Location"]

    def test_contribute_redirects_to_edit_with_query(self, client):
        person = published_person()
        client.force_login(UserFactory())

        response = client.get(
            reverse("catalog:person_contribute", args=[person.slug])
            + "?photo=5&next=/moderation/people/"
        )

        assert response.status_code == 302
        parts = urlsplit(response["Location"])
        assert parts.path == reverse("catalog:person_update", args=[person.slug])
        assert parse_qs(parts.query) == {
            "photo": ["5"],
            "next": ["/moderation/people/"],
        }

    def test_stranger_gets_404_on_draft(self, client):
        person = PersonFactory(status=Status.DRAFT)
        client.force_login(UserFactory())

        response = client.get(reverse("catalog:person_update", args=[person.slug]))

        assert response.status_code == 404

    def test_author_opens_page_for_own_draft(self, client):
        author = UserFactory()
        person = PersonFactory(status=Status.DRAFT, created_by=author, last_name="")
        client.force_login(author)

        response = client.get(reverse("catalog:person_update", args=[person.slug]))

        assert response.status_code == 200

    def test_page_is_noindex_and_not_cached(self, client):
        person = published_person()
        client.force_login(UserFactory())

        response = client.get(reverse("catalog:person_update", args=[person.slug]))

        assert 'content="noindex, nofollow"' in response.content.decode()
        assert "no-cache" in response["Cache-Control"]

    def test_contribution_fills_fields_and_redirects(self, client):
        person = published_person(last_name="", birth_year=None)
        client.force_login(UserFactory())

        response = client.post(
            reverse("catalog:person_update", args=[person.slug]),
            contribute_post_data(person, last_name="Смирнов", birth_year=1971),
        )

        assert response.status_code == 302
        assert response["Location"] == person.get_absolute_url()
        person.refresh_from_db()
        assert person.last_name == "Смирнов"
        assert person.birth_year == 1971
        # Добавленная фамилия должна появиться на сайте без правки админки.
        assert person.public_name.endswith("Смирнов")

    def test_filled_field_is_not_shown_and_listed_as_already_known(self, client):
        person = published_person(last_name="Смирнов", birth_year=1971, middle_name="")
        client.force_login(UserFactory())

        response = client.get(reverse("catalog:person_update", args=[person.slug]))
        page = response.content.decode()

        assert list(response.context["form"].fields) == ["middle_name"]
        assert "Уже указано" in page
        assert "Смирнов" in page
        assert 'name="last_name"' not in page

    def test_contributor_has_no_bio_and_no_visibility(self, client):
        person = published_person(last_name="")
        client.force_login(UserFactory())

        response = client.get(reverse("catalog:person_update", args=[person.slug]))
        page = response.content.decode()

        assert "bio" not in response.context["form"].fields
        assert "name_visibility" not in response.context["form"].fields
        assert 'name="bio"' not in page
        assert 'name="name_visibility"' not in page

    def test_forged_post_does_not_overwrite_filled_field_or_bio(self, client):
        person = published_person(last_name="Смирнов", birth_year=1971, bio="Текст.")
        client.force_login(UserFactory())

        client.post(
            reverse("catalog:person_update", args=[person.slug]),
            contribute_post_data(
                person,
                last_name="Петров",
                birth_year=1980,
                bio="Подделка.",
            ),
        )

        person.refresh_from_db()
        assert person.last_name == "Смирнов"
        assert person.birth_year == 1971
        assert person.bio == "Текст."

    def test_first_name_only_gets_no_fields(self, client):
        person = published_person(
            last_name="",
            birth_year=None,
            name_visibility=NameVisibility.FIRST_NAME_ONLY,
        )
        client.force_login(UserFactory())

        response = client.get(reverse("catalog:person_update", args=[person.slug]))
        assert response.context["form"].fields == {}

        # Подделанный POST не открывает фамилию: поля нет в форме, значит
        # значения в базу не попадают.
        client.post(
            reverse("catalog:person_update", args=[person.slug]),
            contribute_post_data(person, last_name="Смирнов", birth_year=1971),
        )

        person.refresh_from_db()
        assert person.last_name == ""
        assert person.birth_year is None

    def test_contribution_does_not_reset_status(self, client):
        moderator = ModeratorFactory()
        person = published_person(moderated_by=moderator, last_name="")
        client.force_login(UserFactory())

        client.post(
            reverse("catalog:person_update", args=[person.slug]),
            contribute_post_data(person, last_name="Смирнов"),
        )

        person.refresh_from_db()
        assert person.status == Status.PUBLISHED
        assert person.moderated_by == moderator

    def test_contribution_closes_author_correction(self, client):
        author = UserFactory()
        person = published_person(created_by=author, birth_year=None)
        report = ReportFactory(
            content_type=ContentType.objects.get_for_model(person),
            object_id=person.pk,
            reason=ReportReason.WRONG_DATA,
        )
        client.force_login(author)

        client.post(
            reverse("catalog:person_update", args=[person.slug]),
            edit_post_data(person, birth_year=1971),
        )

        report.refresh_from_db()
        assert report.status == ReportStatus.RESOLVED

    def test_nothing_to_fill_shows_notice(self, client):
        person = published_person(
            last_name="Смирнов",
            middle_name="Петрович",
            birth_year=1971,
            name_visibility=NameVisibility.FIRST_NAME_ONLY,
        )
        client.force_login(UserFactory())

        response = client.get(reverse("catalog:person_update", args=[person.slug]))

        assert response.status_code == 200
        assert response.context["form"].fields == {}

    def test_names_block_is_shown_without_remove_checkboxes(self, client):
        person = published_person(last_name="")
        PersonNameFactory(person=person, value="Ваня")
        client.force_login(UserFactory())

        response = client.get(reverse("catalog:person_update", args=[person.slug]))
        page = response.content.decode()

        assert response.context["can_remove_names"] is False
        assert "person-names" in page
        assert 'name="other_names"' in page
        assert 'name="remove_' not in page

    def test_contributor_adds_name_and_team_from_photo(self, client):
        person = published_person()
        team = TeamFactory(status=Status.PUBLISHED)
        photo = PhotoFactory(team=team, year=1994)
        PhotoPersonFactory(photo=photo, person=person)
        client.force_login(UserFactory())

        data = contribute_post_data(person, other_names="Ваня")
        data.update(
            membership_formset_data(
                [
                    {
                        "team_name": team.full_name,
                        "team_id": team.pk,
                        "year_from": 1994,
                        "year_to": 1994,
                    }
                ]
            )
        )
        response = client.post(
            reverse("catalog:person_update", args=[person.slug]) + f"?photo={photo.pk}",
            data,
        )

        assert response.status_code == 302
        assert person.names.filter(value="Ваня").exists()
        membership = person.memberships.get()
        assert membership.team == team
        assert membership.year_from == 1994


class TestPersonNameVariants:
    """Варианты имён: добавление и снятие через единую форму."""

    def test_author_adds_variant(self, client):
        author = UserFactory()
        person = full_person(created_by=author)
        client.force_login(author)

        response = client.post(
            reverse("catalog:person_update", args=[person.slug]),
            edit_post_data(person, other_names="Алеша Петров"),
        )

        assert response.status_code == 302
        assert person.names.filter(value="Алеша Петров").exists()

    def test_stranger_adds_variant_to_published_person(self, client):
        person = published_person()
        client.force_login(UserFactory())

        client.post(
            reverse("catalog:person_update", args=[person.slug]),
            contribute_post_data(person, other_names="Ваня"),
        )

        assert person.names.filter(value="Ваня").exists()

    def test_stranger_cannot_add_variant_to_draft(self, client):
        person = PersonFactory(status=Status.DRAFT)
        client.force_login(UserFactory())

        response = client.post(
            reverse("catalog:person_update", args=[person.slug]),
            contribute_post_data(person, other_names="Ваня"),
        )

        assert response.status_code == 404
        assert not person.names.exists()

    def test_empty_variant_is_not_written(self, client):
        author = UserFactory()
        person = full_person(created_by=author)
        client.force_login(author)

        client.post(
            reverse("catalog:person_update", args=[person.slug]),
            edit_post_data(person, other_names="   "),
        )

        assert not person.names.exists()

    def test_duplicate_variant_is_not_written(self, client):
        author = UserFactory()
        person = full_person(created_by=author)
        PersonNameFactory(person=person, value="Ваня")
        client.force_login(author)

        client.post(
            reverse("catalog:person_update", args=[person.slug]),
            edit_post_data(person, other_names="ВАНЯ"),
        )

        assert person.names.count() == 1

    def test_full_name_is_not_written_as_variant(self, client):
        author = UserFactory()
        person = full_person(created_by=author)
        client.force_login(author)

        client.post(
            reverse("catalog:person_update", args=[person.slug]),
            edit_post_data(person, other_names=person.full_name),
        )

        assert not person.names.exists()

    def test_anonymous_cannot_add_variant(self, client):
        person = published_person()

        response = client.post(
            reverse("catalog:person_update", args=[person.slug]),
            contribute_post_data(person, other_names="Ваня"),
        )

        assert response.status_code == 302
        assert "/accounts/login/" in response["Location"]
        assert not person.names.exists()

    def test_author_removes_variant(self, client):
        author = UserFactory()
        person = full_person(created_by=author)
        variant = PersonNameFactory(person=person)
        client.force_login(author)

        data = edit_post_data(person)
        data[f"remove_{variant.pk}"] = "on"
        response = client.post(
            reverse("catalog:person_update", args=[person.slug]), data
        )

        assert response.status_code == 302
        assert not person.names.exists()

    def test_variant_of_other_person_is_not_removed(self, client):
        author = UserFactory()
        person = full_person(created_by=author)
        other = PersonNameFactory()
        client.force_login(author)

        data = edit_post_data(person)
        data[f"remove_{other.pk}"] = "on"
        response = client.post(
            reverse("catalog:person_update", args=[person.slug]), data
        )

        assert response.status_code == 302
        assert other.__class__.objects.filter(pk=other.pk).exists()

    def test_contributor_cannot_remove_variant(self, client):
        person = published_person()
        variant = PersonNameFactory(person=person, value="Ваня")
        client.force_login(UserFactory())

        data = contribute_post_data(person)
        data[f"remove_{variant.pk}"] = "on"
        client.post(reverse("catalog:person_update", args=[person.slug]), data)

        assert person.names.filter(pk=variant.pk).exists()


class TestPersonMergeRelations:
    """Слияние дубликатов не падает на повторах и не теряет данные."""

    def test_duplicate_membership_is_dropped(self):
        target = PersonFactory()
        source = PersonFactory()
        membership = TeamMembershipFactory(person=target, year_from=1994)
        TeamMembershipFactory(person=source, team=membership.team, year_from=1994)

        source.merge_into(target)

        assert target.memberships.count() == 1
        assert not source.memberships.exists()

    def test_membership_without_year_is_deduplicated(self):
        """`NULL` не равен `NULL`: без проверки строк стало бы две."""
        target = PersonFactory()
        source = PersonFactory()
        membership = TeamMembershipFactory(person=target, year_from=None)
        TeamMembershipFactory(person=source, team=membership.team, year_from=None)

        source.merge_into(target)

        assert target.memberships.count() == 1

    def test_other_membership_is_moved(self):
        target = PersonFactory()
        source = PersonFactory()
        membership = TeamMembershipFactory(person=source, year_from=1988)

        source.merge_into(target)

        membership.refresh_from_db()
        assert membership.person == target

    def test_duplicate_name_variant_is_dropped(self):
        target = PersonFactory()
        source = PersonFactory()
        PersonNameFactory(person=target, value="Ваня")
        PersonNameFactory(person=source, value="Ваня")

        source.merge_into(target)

        assert list(target.names.values_list("value", flat=True)) == ["Ваня"]

    def test_duplicate_photo_mark_is_dropped(self):
        target = PersonFactory()
        source = PersonFactory()
        mark = PhotoPersonFactory(person=target)
        PhotoPersonFactory(person=source, photo=mark.photo)

        source.merge_into(target)

        assert mark.photo.photo_persons.count() == 1
        assert mark.photo.photo_persons.get().person == target

    def test_target_display_name_is_kept(self):
        target = PersonFactory(first_name="Иван", last_name="Смирнов")
        source = PersonFactory(first_name="Пётр", last_name="Иванов")
        PersonNameFactory(person=source, value="Петька")

        source.merge_into(target)

        target.refresh_from_db()
        assert target.display_name == "Иван Смирнов"
