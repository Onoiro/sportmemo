"""Тесты команд и ролей в карточке человека.

Проверяется модуль `apps/catalog/person_teams.py` и два POST-действия
блока «Команды и роли». Дедупликация без года и предел — правила сервиса,
а не представления: их зовут и страница правки, и страница дополнения,
и своя копия в каждой разошлась бы при первом изменении.
"""

import pytest
from django.urls import reverse

from apps.catalog.models import Role, TeamMembership
from apps.catalog.person_teams import (
    MAX_PERSON_MEMBERSHIPS,
    POSITION_CHOICES,
    POSITION_OTHER,
    add_membership,
    can_add_membership,
    can_remove_membership,
    membership_role_from_photo_role,
    photo_team_choices,
    remove_membership,
    update_membership,
)
from apps.core.models import Status
from apps.photos.models import PhotoPersonRole
from tests.factories import (
    ModeratorFactory,
    PersonFactory,
    PhotoFactory,
    PhotoPersonFactory,
    TeamFactory,
    TeamMembershipFactory,
    UserFactory,
)

pytestmark = pytest.mark.django_db


def published_person(**overrides):
    data = {"status": Status.PUBLISHED}
    data.update(overrides)
    return PersonFactory(**data)


def published_team(**overrides):
    data = {"status": Status.PUBLISHED}
    data.update(overrides)
    return TeamFactory(**data)


def membership_data(team, **overrides):
    data = {
        "team_name": team.full_name,
        "year_from": 1994,
        "year_to": 1994,
        "role": Role.PLAYER,
    }
    data.update(overrides)
    return data


class TestAddMembership:
    def test_same_team_without_year_is_not_duplicated(self):
        person = PersonFactory()
        team = TeamFactory()
        user = UserFactory()

        first = add_membership(person, team, year_from=None, user=user)
        second = add_membership(person, team, year_from=None, user=user)

        assert first is not None
        assert second is None
        # `UniqueConstraint` членства без года не держит: дубль ловит сервис.
        assert person.memberships.filter(team=team).count() == 1

    def test_different_role_is_a_separate_membership(self):
        person = PersonFactory()
        team = TeamFactory()

        add_membership(person, team, year_from=1994, role=Role.PLAYER)
        coach = add_membership(person, team, year_from=1994, role=Role.COACH)

        assert coach is not None
        assert person.memberships.count() == 2

    def test_limit_stops_new_memberships(self):
        person = PersonFactory()
        for _ in range(MAX_PERSON_MEMBERSHIPS):
            TeamMembershipFactory(person=person, team=TeamFactory(), year_from=None)

        assert add_membership(person, TeamFactory(), year_from=2000) is None
        assert person.memberships.count() == MAX_PERSON_MEMBERSHIPS

    def test_added_by_is_saved(self):
        person = PersonFactory()
        user = UserFactory()

        membership = add_membership(person, TeamFactory(), user=user)

        assert membership.created_by == user

    def test_position_is_saved(self):
        person = PersonFactory()

        membership = add_membership(
            person, TeamFactory(), year_from=1994, position="питчер"
        )

        membership.refresh_from_db()
        assert membership.position == "питчер"

    def test_position_defaults_to_empty(self):
        person = PersonFactory()

        membership = add_membership(person, TeamFactory(), year_from=1994)

        assert membership.position == ""


class TestPositionChoices:
    def test_other_option_is_present(self):
        values = [value for value, _label in POSITION_CHOICES]
        assert POSITION_OTHER in values

    def test_values_are_unique(self):
        values = [value for value, _label in POSITION_CHOICES]
        assert len(values) == len(set(values))

    def test_every_choice_has_a_label(self):
        for _value, label in POSITION_CHOICES:
            assert str(label).strip()


class TestUpdateMembership:
    def test_changes_team_years_role_and_position(self):
        person = PersonFactory()
        membership = TeamMembershipFactory(person=person, year_from=1994)
        team = TeamFactory()

        result = update_membership(
            person,
            membership,
            team=team,
            year_from=1998,
            year_to=2000,
            role=Role.COACH,
            position="кэтчер",
        )

        assert result is True
        membership.refresh_from_db()
        assert membership.team == team
        assert membership.year_from == 1998
        assert membership.year_to == 2000
        assert membership.role == Role.COACH
        assert membership.position == "кэтчер"

    def test_keeps_number_and_note(self):
        person = PersonFactory()
        membership = TeamMembershipFactory(person=person, number="17", note="капитан")

        update_membership(
            person,
            membership,
            team=TeamFactory(),
            year_from=1994,
            year_to=1995,
            role=Role.PLAYER,
            position="",
        )

        membership.refresh_from_db()
        assert membership.number == "17"
        assert membership.note == "капитан"

    def test_foreign_membership_is_not_changed(self):
        person = PersonFactory()
        membership = TeamMembershipFactory()
        old_team = membership.team

        result = update_membership(
            person,
            membership,
            team=TeamFactory(),
            year_from=1994,
            year_to=1994,
            role=Role.PLAYER,
            position="",
        )

        assert result is False
        membership.refresh_from_db()
        assert membership.team == old_team

    def test_duplicate_is_rejected(self):
        person = PersonFactory()
        team = TeamFactory()
        TeamMembershipFactory(
            person=person, team=team, year_from=1994, role=Role.PLAYER
        )
        membership = TeamMembershipFactory(
            person=person, team=team, year_from=1995, role=Role.PLAYER
        )

        result = update_membership(
            person,
            membership,
            team=team,
            year_from=1994,
            year_to=1994,
            role=Role.PLAYER,
            position="",
        )

        assert result is False
        membership.refresh_from_db()
        assert membership.year_from == 1995

    def test_same_row_is_not_its_own_duplicate(self):
        person = PersonFactory()
        team = TeamFactory()
        membership = TeamMembershipFactory(
            person=person, team=team, year_from=1994, role=Role.PLAYER
        )

        result = update_membership(
            person,
            membership,
            team=team,
            year_from=1994,
            year_to=1994,
            role=Role.PLAYER,
            position="питчер",
        )

        assert result is True
        membership.refresh_from_db()
        assert membership.position == "питчер"


class TestPhotoRole:
    def test_player_and_coach_become_memberships(self):
        assert membership_role_from_photo_role(PhotoPersonRole.PLAYER) == Role.PLAYER
        assert membership_role_from_photo_role(PhotoPersonRole.COACH) == Role.COACH

    def test_other_roles_do_not(self):
        for role in (
            PhotoPersonRole.UMPIRE,
            PhotoPersonRole.SPECTATOR,
            PhotoPersonRole.PHOTOGRAPHER,
            PhotoPersonRole.OTHER,
        ):
            assert membership_role_from_photo_role(role) is None

    def test_photo_team_choices_start_with_primary(self):
        primary = TeamFactory(name="Основная")
        extra = TeamFactory(name="Дополнительная")
        photo = PhotoFactory(team=primary)
        photo.extra_teams.add(extra)

        assert photo_team_choices(photo) == (primary, extra)


class TestCanAddMembership:
    def test_anonymous_cannot_add(self):
        person = published_person()
        assert not can_add_membership(None, person, published_team())

    def test_stranger_adds_team_from_photo(self):
        person = published_person()
        team = published_team()
        photo = PhotoFactory(team=team)
        PhotoPersonFactory(photo=photo, person=person)

        assert can_add_membership(UserFactory(), person, team)

    def test_stranger_cannot_add_other_team(self):
        person = published_person()
        assert not can_add_membership(UserFactory(), person, published_team())

    def test_author_adds_any_team(self):
        author = UserFactory()
        person = published_person(created_by=author)
        assert can_add_membership(author, person, published_team())

    def test_trusted_adds_any_team_on_published(self):
        person = published_person()
        trusted = UserFactory(is_trusted=True)
        assert can_add_membership(trusted, person, published_team())

    def test_trusted_cannot_add_team_to_draft(self):
        person = PersonFactory()
        trusted = UserFactory(is_trusted=True)
        assert not can_add_membership(trusted, person, published_team())


class TestCanRemoveMembership:
    def test_adder_can_remove(self):
        person = published_person()
        user = UserFactory()
        membership = add_membership(person, published_team(), user=user)

        assert can_remove_membership(user, person, membership)

    def test_stranger_cannot_remove(self):
        person = published_person()
        membership = TeamMembershipFactory(person=person)

        assert not can_remove_membership(UserFactory(), person, membership)

    def test_author_and_moderator_can_remove(self):
        author = UserFactory()
        person = published_person(created_by=author)
        membership = TeamMembershipFactory(person=person)

        assert can_remove_membership(author, person, membership)
        assert can_remove_membership(ModeratorFactory(), person, membership)

    def test_membership_of_other_person_is_not_removed(self):
        person = published_person()
        membership = TeamMembershipFactory()

        assert not remove_membership(person, membership)
        assert TeamMembership.objects.filter(pk=membership.pk).exists()


class TestMembershipPage:
    def test_photo_year_is_the_default(self, client):
        author = UserFactory()
        person = published_person(created_by=author)
        photo = PhotoFactory(year=1994)
        PhotoPersonFactory(photo=photo, person=person)
        client.force_login(author)

        response = client.get(
            reverse("catalog:person_update", args=[person.slug]) + f"?photo={photo.pk}"
        )

        form = response.context["membership_form"]
        assert form.initial["year_from"] == 1994
        assert form.initial["year_to"] == 1994

    def test_stranger_adds_team_from_photo(self, client):
        person = published_person()
        team = published_team()
        photo = PhotoFactory(team=team, year=1994)
        PhotoPersonFactory(photo=photo, person=person)
        client.force_login(UserFactory())

        response = client.post(
            reverse("catalog:person_membership_add", args=[person.slug]),
            membership_data(team, photo=photo.pk),
        )

        assert response.status_code == 302
        membership = person.memberships.get()
        assert membership.team == team
        assert membership.year_from == 1994

    def test_stranger_cannot_add_other_team(self, client):
        person = published_person()
        client.force_login(UserFactory())

        response = client.post(
            reverse("catalog:person_membership_add", args=[person.slug]),
            membership_data(published_team()),
        )

        assert response.status_code == 302
        assert not person.memberships.exists()

    def test_author_adds_other_team(self, client):
        author = UserFactory()
        person = published_person(created_by=author)
        team = published_team()
        client.force_login(author)

        response = client.post(
            reverse("catalog:person_membership_add", args=[person.slug]),
            membership_data(team),
        )

        assert response.status_code == 302
        assert person.memberships.filter(team=team).exists()

    def test_unknown_team_is_not_written(self, client):
        author = UserFactory()
        person = published_person(created_by=author)
        client.force_login(author)

        response = client.post(
            reverse("catalog:person_membership_add", args=[person.slug]),
            membership_data(TeamFactory(name="Неизвестные")),
        )

        # Ошибка показывается рядом с формой, а не сообщением наверху:
        # блок стоит внизу страницы, и сообщение было вне экрана.
        assert response.status_code == 400
        assert not person.memberships.exists()

    def test_error_explains_unpublished_team(self, client):
        author = UserFactory()
        person = published_person(created_by=author)
        client.force_login(author)

        response = client.post(
            reverse("catalog:person_membership_add", args=[person.slug]),
            membership_data(TeamFactory(name="Неизвестные")),
        )

        page = response.content.decode()
        assert "Не удалось найти" in page
        assert "ещё не опубликовал" in page

    def test_draft_team_from_photo_is_added(self, client):
        """Команда-черновик со снимка находится: подсказка её предлагала.

        Подсказка `<datalist>` строится из команд на фото человека и черновик
        туда попадает. Резолв обязан смотреть на то же множество, иначе
        человек выбирает команду из списка и получает «Не удалось найти».
        """
        person = published_person()
        team = TeamFactory(name="Москвич", city="Москва", status=Status.DRAFT)
        photo = PhotoFactory(team=team, year=2015)
        PhotoPersonFactory(photo=photo, person=person)
        client.force_login(UserFactory())

        response = client.post(
            reverse("catalog:person_membership_add", args=[person.slug]),
            membership_data(team, year_from=2015, year_to=2015),
        )

        assert response.status_code == 302
        membership = person.memberships.get()
        assert membership.team == team
        assert membership.year_from == 2015

    def test_return_url_leads_to_block(self, client):
        """После действия человек возвращается к блоку, а не к началу."""
        author = UserFactory()
        person = published_person(created_by=author)
        photo = PhotoFactory(year=1994)
        PhotoPersonFactory(photo=photo, person=person)
        client.force_login(author)

        response = client.get(
            reverse("catalog:person_update", args=[person.slug]) + f"?photo={photo.pk}"
        )

        next_url = response.context["memberships_next_url"]
        assert next_url.endswith("#person-teams")
        assert f"?photo={photo.pk}" in next_url
        assert response.context["names_next_url"].endswith("#person-names")

    def test_year_to_before_year_from_is_rejected(self, client):
        author = UserFactory()
        person = published_person(created_by=author)
        team = published_team()
        client.force_login(author)

        client.post(
            reverse("catalog:person_membership_add", args=[person.slug]),
            membership_data(team, year_from=1998, year_to=1994),
        )

        assert not person.memberships.exists()

    def test_duplicate_does_not_create_second_row(self, client):
        author = UserFactory()
        person = published_person(created_by=author)
        team = published_team()
        client.force_login(author)
        url = reverse("catalog:person_membership_add", args=[person.slug])

        client.post(url, membership_data(team))
        client.post(url, membership_data(team))

        assert person.memberships.count() == 1

    def test_adder_removes_membership(self, client):
        person = published_person()
        user = UserFactory()
        membership = add_membership(person, published_team(), user=user)
        client.force_login(user)

        response = client.post(
            reverse(
                "catalog:person_membership_remove",
                args=[person.slug, membership.pk],
            )
        )

        assert response.status_code == 302
        assert not person.memberships.exists()

    def test_stranger_cannot_remove_membership(self, client):
        person = published_person()
        membership = TeamMembershipFactory(person=person)
        client.force_login(UserFactory())

        client.post(
            reverse(
                "catalog:person_membership_remove",
                args=[person.slug, membership.pk],
            )
        )

        assert person.memberships.filter(pk=membership.pk).exists()

    def test_membership_of_other_person_is_not_removed_by_url(self, client):
        author = UserFactory()
        person = published_person(created_by=author)
        other = TeamMembershipFactory()
        client.force_login(author)

        client.post(
            reverse(
                "catalog:person_membership_remove",
                args=[person.slug, other.pk],
            )
        )

        assert TeamMembership.objects.filter(pk=other.pk).exists()

    def test_anonymous_is_redirected_to_login(self, client):
        person = published_person()

        response = client.post(
            reverse("catalog:person_membership_add", args=[person.slug]),
            membership_data(published_team()),
        )

        assert response.status_code == 302
        assert "/accounts/login/" in response["Location"]
        assert not person.memberships.exists()

    def test_block_is_shown_on_both_pages(self, client):
        author = UserFactory()
        person = published_person(created_by=author)
        client.force_login(author)

        for name in ("catalog:person_update", "catalog:person_contribute"):
            response = client.get(reverse(name, args=[person.slug]))
            assert "membership_form" in response.context
            assert "person-teams" in response.content.decode()
