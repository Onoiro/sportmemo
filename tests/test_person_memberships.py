"""Тесты команд и ролей в карточке человека.

Проверяется модуль `apps/catalog/person_teams.py` и два POST-действия
блока «Команды и роли». Дедупликация без года и предел — правила сервиса,
а не представления: их зовут и страница правки, и страница дополнения,
и своя копия в каждой разошлась бы при первом изменении.
"""

from urllib.parse import parse_qs, urlsplit

import pytest
from django import forms
from django.http import QueryDict
from django.urls import reverse
from django.utils import timezone

from apps.catalog.models import Role, TeamMembership
from apps.catalog.person_forms import TeamMembershipFormSet, TeamMembershipRowForm
from apps.catalog.person_teams import (
    MAX_PERSON_MEMBERSHIPS,
    POSITION_CHOICES,
    POSITION_OTHER,
    add_membership,
    can_add_membership,
    can_remove_membership,
    career_entries,
    membership_role_from_photo_role,
    person_photo_teams,
    person_positions,
    remove_membership,
    update_membership,
)
from apps.catalog.positions import (
    MAX_POSITION_LENGTH,
    POSITION_VALUES,
    normalize_positions,
    positions_label,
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


def choice_values(value):
    """Значения чекбоксов позиции: список, строка или пусто."""
    if value in (None, ""):
        return []
    if isinstance(value, (list, tuple, set)):
        return [str(item) for item in value if str(item)]
    return [str(value)]


def formset_data(rows, *, initial=0, prefix="memberships"):
    data = QueryDict(mutable=True)
    data[f"{prefix}-TOTAL_FORMS"] = str(len(rows))
    data[f"{prefix}-INITIAL_FORMS"] = str(initial)
    data[f"{prefix}-MIN_NUM_FORMS"] = "0"
    data[f"{prefix}-MAX_NUM_FORMS"] = "1000"
    defaults = {
        "team_name": "",
        "team_id": "",
        "year_from": "",
        "year_to": "",
        "role": Role.PLAYER,
        "position_choice": [],
        "position_other": "",
        "DELETE": "",
    }
    for index, row in enumerate(rows):
        values = dict(defaults)
        values.update(row)
        for name, value in values.items():
            key = f"{prefix}-{index}-{name}"
            if name == "position_choice":
                choices = choice_values(value)
                if choices:
                    data.setlist(key, choices)
                continue
            data[key] = "" if value is None else str(value)
    return data


def row_for(membership, **overrides):
    """Данные строки существующего членства, как их отрисует форма."""
    known = []
    unknown = []
    for value in normalize_positions(membership.position):
        if value in POSITION_VALUES and value != POSITION_OTHER:
            known.append(value)
        else:
            unknown.append(value)
    position_choice = list(known)
    if unknown:
        position_choice.append(POSITION_OTHER)
    data = {
        "id": membership.pk,
        "team_name": membership.team.full_name,
        "team_id": membership.team_id,
        "year_from": membership.year_from,
        "year_to": membership.year_to,
        "role": membership.role,
        "position_choice": position_choice,
        "position_other": ", ".join(unknown),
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
            person, TeamFactory(), year_from=1994, position="pitcher"
        )

        membership.refresh_from_db()
        assert membership.position == "pitcher"

    def test_position_is_normalized_on_add(self):
        person = PersonFactory()

        membership = add_membership(
            person,
            TeamFactory(),
            year_from=1994,
            position="3rd base, Pitcher",
        )

        membership.refresh_from_db()
        assert membership.position == "pitcher, 3rd base"

    def test_long_position_is_cut_to_field_limit(self):
        person = PersonFactory()
        value = ", ".join(f"позиция номер {index}" for index in range(40))

        membership = add_membership(
            person, TeamFactory(), year_from=1994, position=value
        )

        membership.refresh_from_db()
        assert len(membership.position) <= MAX_POSITION_LENGTH
        assert membership.position.startswith("позиция номер 0")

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

    def test_positions_are_written_in_english(self):
        """Позиции записаны по-английски, как принято в бейсболе."""
        values = {value for value, _label in POSITION_CHOICES}
        assert {"pitcher", "catcher", "1st base", "shortstop", "DH"} <= values
        assert "дизайн-хиттер" not in values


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
            position="catcher",
        )

        assert result is True
        membership.refresh_from_db()
        assert membership.team == team
        assert membership.year_from == 1998
        assert membership.year_to == 2000
        assert membership.role == Role.COACH
        assert membership.position == "catcher"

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
            position="pitcher",
        )

        assert result is True
        membership.refresh_from_db()
        assert membership.position == "pitcher"

    def test_position_is_normalized_on_update(self):
        person = PersonFactory()
        membership = TeamMembershipFactory(person=person, position="")

        update_membership(
            person,
            membership,
            team=membership.team,
            year_from=1994,
            year_to=1994,
            role=Role.PLAYER,
            position="3rd base, PITCHER",
        )

        membership.refresh_from_db()
        assert membership.position == "pitcher, 3rd base"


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


class TestPersonPhotoTeams:
    """Снимок подтверждает эффективную команду отметки, а не все команды."""

    def test_only_effective_team_is_confirmed(self):
        person = published_person()
        primary = published_team(name="Основная")
        extra = published_team(name="Дополнительная")
        photo = PhotoFactory(team=primary)
        photo.extra_teams.add(extra)
        PhotoPersonFactory(photo=photo, person=person)

        assert list(person_photo_teams(person)) == [primary]

    def test_explicit_team_is_confirmed(self):
        person = published_person()
        primary = published_team(name="Основная")
        extra = published_team(name="Дополнительная")
        photo = PhotoFactory(team=primary)
        photo.extra_teams.add(extra)
        PhotoPersonFactory(photo=photo, person=person, team=extra)

        assert list(person_photo_teams(person)) == [extra]

    def test_non_playing_role_confirms_nothing(self):
        person = published_person()
        team = published_team(name="Основная")
        photo = PhotoFactory(team=team)
        PhotoPersonFactory(photo=photo, person=person, role="umpire")

        assert not person_photo_teams(person).exists()

    def test_open_photo_uses_link_team(self):
        person = published_person()
        primary = published_team(name="Основная")
        extra = published_team(name="Дополнительная")
        photo = PhotoFactory(team=primary)
        photo.extra_teams.add(extra)
        PhotoPersonFactory(photo=photo, person=person, team=extra)

        assert list(person_photo_teams(person, photo)) == [extra]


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

    def test_stranger_cannot_add_extra_team_of_other_link(self):
        person = published_person()
        primary = published_team(name="Основная")
        extra = published_team(name="Дополнительная")
        photo = PhotoFactory(team=primary)
        photo.extra_teams.add(extra)
        PhotoPersonFactory(photo=photo, person=person)

        assert not can_add_membership(UserFactory(), person, extra)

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

    def test_trusted_cannot_add_any_team_with_live_owner(self):
        person = published_person()
        owner = UserFactory()
        owner.person = person
        owner.save(update_fields=["person"])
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


def edit_form_data(person, rows=None, **overrides):
    """Данные единой формы автора: основное плюс формсет карьеры."""
    data = {
        "first_name": person.first_name,
        "last_name": person.last_name,
        "middle_name": person.middle_name,
        "birth_year": person.birth_year or "",
        "death_year": person.death_year or "",
        "bio": person.bio,
        "other_names": "",
    }
    data.update(overrides)
    data.update(formset_data(rows or []))
    return data


class TestMembershipPage:
    def test_photo_is_preserved_in_context(self, client):
        author = UserFactory()
        person = published_person(created_by=author)
        photo = PhotoFactory(year=1994)
        PhotoPersonFactory(photo=photo, person=person)
        client.force_login(author)

        response = client.get(
            reverse("catalog:person_update", args=[person.slug]) + f"?photo={photo.pk}"
        )

        assert response.context["photo"] == photo.pk

    def test_stranger_adds_team_from_photo(self, client):
        person = published_person()
        team = published_team()
        photo = PhotoFactory(team=team, year=1994)
        PhotoPersonFactory(photo=photo, person=person)
        client.force_login(UserFactory())

        response = client.post(
            reverse("catalog:person_update", args=[person.slug]) + f"?photo={photo.pk}",
            {
                "other_names": "",
                **formset_data([membership_data(team, team_id=team.pk)], initial=0),
            },
        )

        assert response.status_code == 302
        membership = person.memberships.get()
        assert membership.team == team
        assert membership.year_from == 1994

    def test_stranger_cannot_add_other_team(self, client):
        person = published_person()
        client.force_login(UserFactory())

        response = client.post(
            reverse("catalog:person_update", args=[person.slug]),
            {
                "other_names": "",
                **formset_data([membership_data(published_team())], initial=0),
            },
        )

        assert response.status_code == 400
        assert not person.memberships.exists()

    def test_author_adds_other_team(self, client):
        author = UserFactory()
        person = published_person(created_by=author)
        team = published_team()
        client.force_login(author)

        response = client.post(
            reverse("catalog:person_update", args=[person.slug]),
            edit_form_data(person, [membership_data(team, team_id=team.pk)]),
        )

        assert response.status_code == 302
        assert person.memberships.filter(team=team).exists()

    def test_unknown_team_is_not_written(self, client):
        author = UserFactory()
        person = published_person(created_by=author)
        client.force_login(author)

        response = client.post(
            reverse("catalog:person_update", args=[person.slug]),
            edit_form_data(person, [membership_data(TeamFactory(name="Неизвестные"))]),
        )

        assert response.status_code == 400
        assert not person.memberships.exists()

    def test_error_explains_unpublished_team_and_offers_create_link(self, client):
        author = UserFactory()
        person = published_person(created_by=author)
        client.force_login(author)

        response = client.post(
            reverse("catalog:person_update", args=[person.slug]),
            edit_form_data(person, [membership_data(TeamFactory(name="Неизвестные"))]),
        )

        page = response.content.decode()
        assert "Не удалось найти" in page
        assert "ещё не опубликовал" in page
        assert reverse("catalog:team_create") in page

    def test_draft_team_from_photo_is_added(self, client):
        """Команда-черновик со снимка находится: подсказка её предлагала."""
        person = published_person()
        team = TeamFactory(name="Москвич", city="Москва", status=Status.DRAFT)
        photo = PhotoFactory(team=team, year=2015)
        PhotoPersonFactory(photo=photo, person=person)
        client.force_login(UserFactory())

        response = client.post(
            reverse("catalog:person_update", args=[person.slug]) + f"?photo={photo.pk}",
            {
                "other_names": "",
                **formset_data(
                    [membership_data(team, year_from=2015, year_to=2015)],
                    initial=0,
                ),
            },
        )

        assert response.status_code == 302
        membership = person.memberships.get()
        assert membership.team == team
        assert membership.year_from == 2015

    def test_year_to_before_year_from_is_rejected(self, client):
        author = UserFactory()
        person = published_person(created_by=author)
        team = published_team()
        client.force_login(author)

        response = client.post(
            reverse("catalog:person_update", args=[person.slug]),
            edit_form_data(
                person,
                [membership_data(team, team_id=team.pk, year_from=1998, year_to=1994)],
            ),
        )

        assert response.status_code == 400
        assert not person.memberships.exists()

    def test_duplicate_does_not_create_second_row(self, client):
        author = UserFactory()
        person = published_person(created_by=author)
        team = published_team()
        client.force_login(author)
        url = reverse("catalog:person_update", args=[person.slug])

        client.post(
            url, edit_form_data(person, [membership_data(team, team_id=team.pk)])
        )
        response = client.post(
            url, edit_form_data(person, [membership_data(team, team_id=team.pk)])
        )

        assert response.status_code == 302
        assert person.memberships.count() == 1

    def test_adder_removes_membership(self, client):
        person = published_person()
        user = UserFactory()
        membership = add_membership(person, published_team(), user=user)
        client.force_login(user)

        response = client.post(
            reverse("catalog:person_update", args=[person.slug]),
            {
                "other_names": "",
                **formset_data([{"id": membership.pk, "DELETE": "on"}], initial=1),
            },
        )

        assert response.status_code == 302
        assert not person.memberships.exists()

    def test_stranger_cannot_remove_membership(self, client):
        person = published_person()
        membership = TeamMembershipFactory(person=person)
        client.force_login(UserFactory())

        client.post(
            reverse("catalog:person_update", args=[person.slug]),
            {
                "other_names": "",
                **formset_data([{"id": membership.pk, "DELETE": "on"}], initial=1),
            },
        )

        assert person.memberships.filter(pk=membership.pk).exists()

    def test_membership_of_other_person_is_not_removed(self, client):
        author = UserFactory()
        person = published_person(created_by=author)
        other = TeamMembershipFactory()
        client.force_login(author)

        client.post(
            reverse("catalog:person_update", args=[person.slug]),
            edit_form_data(person, [{"id": other.pk, "DELETE": "on"}], initial=1),
        )

        assert TeamMembership.objects.filter(pk=other.pk).exists()

    def test_anonymous_is_redirected_to_login(self, client):
        person = published_person()

        response = client.post(
            reverse("catalog:person_update", args=[person.slug]),
            {
                "other_names": "",
                **formset_data([membership_data(published_team())], initial=0),
            },
        )

        assert response.status_code == 302
        assert "/accounts/login/" in response["Location"]
        assert not person.memberships.exists()

    def test_block_is_shown_on_edit_page(self, client):
        author = UserFactory()
        person = published_person(created_by=author)
        client.force_login(author)

        response = client.get(reverse("catalog:person_update", args=[person.slug]))

        assert "formset" in response.context
        assert "person-teams" in response.content.decode()

    def test_team_query_prefills_first_extra_row(self, client):
        author = UserFactory()
        person = published_person(created_by=author)
        team = published_team()
        client.force_login(author)

        response = client.get(
            reverse("catalog:person_update", args=[person.slug]) + f"?team={team.pk}"
        )

        extra = response.context["formset"].extra_forms[0]
        assert extra.initial["team_name"] == team.full_name
        assert extra.initial["team_id"] == team.pk

    def test_create_team_link_keeps_photo_in_next(self, client):
        author = UserFactory()
        person = published_person(created_by=author)
        photo = PhotoFactory(year=1994)
        PhotoPersonFactory(photo=photo, person=person)
        client.force_login(author)

        response = client.post(
            reverse("catalog:person_update", args=[person.slug]) + f"?photo={photo.pk}",
            edit_form_data(person, [membership_data(TeamFactory(name="Неизвестные"))]),
        )

        page = response.content.decode()
        assert f"?photo={photo.pk}" in page
        assert reverse("catalog:team_create") in page


class TestMembershipFormSet:
    def test_get_has_no_empty_rows(self):
        """Пустых строк заранее нет: их добавляет кнопка «Добавить команду»."""
        person = published_person()
        formset = TeamMembershipFormSet(instance=person, user=person.created_by)

        assert len(formset.extra_forms) == 0

    def test_empty_rows_are_valid_without_js(self):
        person = published_person()
        data = formset_data([{}, {}])

        formset = TeamMembershipFormSet(data, instance=person, user=person.created_by)

        assert formset.is_valid(), formset.errors
        assert formset.save() == (0, 0, 0)
        assert not person.memberships.exists()

    def test_blank_row_sends_empty_role_and_position(self):
        """У роли и позиции есть пустой вариант: пустая строка не считается
        заполненной и не просит команду."""
        person = published_person()
        data = formset_data(
            [
                {
                    "team_name": "",
                    "team_id": "",
                    "year_from": "",
                    "year_to": "",
                    "role": "",
                    "position_choice": "",
                    "position_other": "",
                }
            ]
        )

        formset = TeamMembershipFormSet(data, instance=person, user=person.created_by)

        assert formset.is_valid(), formset.errors
        assert formset.save() == (0, 0, 0)

    def test_row_form_has_blank_role_and_position_choices(self):
        person = published_person()
        formset = TeamMembershipFormSet(
            instance=person, user=person.created_by, extra_rows=1
        )
        form = formset.extra_forms[0]

        assert form.fields["role"].choices[0][0] == ""
        field = form.fields["position_choice"]
        assert isinstance(field, forms.MultipleChoiceField)
        assert all(value != "" for value, _label in field.choices)
        assert POSITION_OTHER in [value for value, _label in field.choices]

    def test_author_adds_row(self):
        person = published_person()
        team = published_team()
        data = formset_data(
            [
                {
                    "team_name": team.full_name,
                    "team_id": team.pk,
                    "year_from": 1994,
                    "year_to": 1995,
                    "role": Role.PLAYER,
                    "position_choice": "pitcher",
                }
            ]
        )

        formset = TeamMembershipFormSet(data, instance=person, user=person.created_by)

        assert formset.is_valid(), formset.errors
        assert formset.save() == (1, 0, 0)
        membership = person.memberships.get()
        assert membership.team == team
        assert membership.year_from == 1994
        assert membership.year_to == 1995
        assert membership.position == "pitcher"
        assert membership.created_by == person.created_by

    def test_author_updates_existing_row(self):
        person = published_person()
        old_team = published_team()
        new_team = published_team()
        membership = TeamMembershipFactory(
            person=person,
            team=old_team,
            year_from=1994,
            year_to=1995,
            role=Role.PLAYER,
            position="pitcher",
        )
        data = formset_data(
            [
                row_for(
                    membership,
                    team_name=new_team.full_name,
                    team_id=new_team.pk,
                    year_to=1998,
                    role=Role.COACH,
                    position_choice=POSITION_OTHER,
                    position_other="капитан",
                )
            ],
            initial=1,
        )

        formset = TeamMembershipFormSet(data, instance=person, user=person.created_by)

        assert formset.is_valid(), formset.errors
        assert formset.save() == (0, 1, 0)
        membership.refresh_from_db()
        assert membership.team == new_team
        assert membership.year_to == 1998
        assert membership.role == Role.COACH
        assert membership.position == "капитан"

    def test_author_removes_existing_row(self):
        person = published_person()
        membership = TeamMembershipFactory(person=person)
        data = formset_data([row_for(membership, DELETE="on")], initial=1)

        formset = TeamMembershipFormSet(data, instance=person, user=person.created_by)

        assert formset.is_valid(), formset.errors
        assert formset.save() == (0, 0, 1)
        assert not person.memberships.filter(pk=membership.pk).exists()

    def test_contributor_sees_only_own_removable_rows(self):
        person = published_person()
        contributor = UserFactory()
        own = TeamMembershipFactory(person=person, created_by=contributor)
        TeamMembershipFactory(person=person)

        formset = TeamMembershipFormSet(instance=person, user=contributor)

        assert len(formset.initial_forms) == 1
        assert formset.initial_forms[0].instance == own
        assert set(formset.initial_forms[0].fields) == {"id", "DELETE"}

    def test_contributor_adds_team_from_photo(self):
        person = published_person()
        team = published_team()
        photo = PhotoFactory(team=team, year=1994)
        PhotoPersonFactory(photo=photo, person=person)
        contributor = UserFactory()
        data = formset_data(
            [
                {
                    "team_name": team.full_name,
                    "year_from": 1994,
                    "year_to": 1994,
                }
            ]
        )

        formset = TeamMembershipFormSet(data, instance=person, user=contributor)

        assert formset.is_valid(), formset.errors
        assert formset.save() == (1, 0, 0)
        membership = person.memberships.get()
        assert membership.team == team
        assert membership.created_by == contributor

    def test_contributor_cannot_add_other_team(self):
        person = published_person()
        contributor = UserFactory()
        data = formset_data([{"team_name": published_team().full_name}])

        formset = TeamMembershipFormSet(data, instance=person, user=contributor)

        assert not formset.is_valid()
        errors = formset.forms[0].errors["team_name"]
        assert "только автор карточки или модератор" in " ".join(errors)
        assert not person.memberships.exists()

    def test_contributor_cannot_edit_own_row(self):
        person = published_person()
        contributor = UserFactory()
        own = TeamMembershipFactory(
            person=person, created_by=contributor, year_from=1994
        )
        other_team = published_team()
        data = formset_data(
            [
                row_for(
                    own,
                    team_name=other_team.full_name,
                    year_from=2000,
                    year_to=2001,
                )
            ],
            initial=1,
        )

        formset = TeamMembershipFormSet(data, instance=person, user=contributor)

        assert formset.is_valid(), formset.errors
        assert formset.save() == (0, 0, 0)
        own.refresh_from_db()
        assert own.team != other_team
        assert own.year_from == 1994

    def test_contributor_removes_own_row(self):
        person = published_person()
        contributor = UserFactory()
        own = TeamMembershipFactory(person=person, created_by=contributor)
        data = formset_data([{"id": own.pk, "DELETE": "on"}], initial=1)

        formset = TeamMembershipFormSet(data, instance=person, user=contributor)

        assert formset.is_valid(), formset.errors
        assert formset.save() == (0, 0, 1)
        assert not person.memberships.filter(pk=own.pk).exists()

    def test_contributor_cannot_remove_foreign_row_by_url(self):
        person = published_person()
        contributor = UserFactory()
        foreign = TeamMembershipFactory(person=person)
        data = formset_data([{"id": foreign.pk, "DELETE": "on"}], initial=1)

        formset = TeamMembershipFormSet(data, instance=person, user=contributor)

        formset.is_valid()
        formset.save()
        assert person.memberships.filter(pk=foreign.pk).exists()

    def test_team_id_disambiguates_same_full_name(self):
        person = published_person()
        author = person.created_by
        first = published_team(name="Соколы", city="Москва")
        second = published_team(name="Соколы", city="Москва")
        base_row = {"team_name": first.full_name}

        without_id = formset_data([dict(base_row)], initial=0)
        ambiguous = TeamMembershipFormSet(without_id, instance=person, user=author)
        assert not ambiguous.is_valid()

        with_id = formset_data([dict(base_row, team_id=first.pk)], initial=0)
        resolved = TeamMembershipFormSet(with_id, instance=person, user=author)
        assert resolved.is_valid(), resolved.errors
        assert resolved.save() == (1, 0, 0)
        assert person.memberships.get().team == first
        assert second.pk != first.pk

    def test_team_id_with_other_name_does_not_win(self):
        person = published_person()
        author = person.created_by
        first = published_team(name="Первая")
        second = published_team(name="Вторая")
        data = formset_data(
            [{"team_name": first.full_name, "team_id": second.pk}], initial=0
        )

        formset = TeamMembershipFormSet(data, instance=person, user=author)

        assert formset.is_valid(), formset.errors
        assert formset.save() == (1, 0, 0)
        assert person.memberships.get().team == first

    def test_duplicate_new_row_is_an_error(self):
        person = published_person()
        author = person.created_by
        team = published_team()
        existing = TeamMembershipFactory(
            person=person, team=team, year_from=1994, role=Role.PLAYER
        )
        data = formset_data(
            [
                row_for(existing),
                {
                    "team_name": team.full_name,
                    "year_from": 1994,
                    "role": Role.PLAYER,
                },
            ],
            initial=1,
        )

        formset = TeamMembershipFormSet(data, instance=person, user=author)

        assert not formset.is_valid()
        errors = formset.forms[1].errors["team_name"]
        assert "уже указана" in " ".join(errors)

    def test_changing_row_into_duplicate_is_an_error(self):
        person = published_person()
        author = person.created_by
        team = published_team()
        first = TeamMembershipFactory(
            person=person, team=team, year_from=1994, role=Role.PLAYER
        )
        second = TeamMembershipFactory(
            person=person, team=published_team(), year_from=1995, role=Role.PLAYER
        )
        data = formset_data(
            [
                row_for(first),
                row_for(
                    second,
                    team_name=team.full_name,
                    team_id=team.pk,
                    year_from=1994,
                    role=Role.PLAYER,
                ),
            ],
            initial=2,
        )

        formset = TeamMembershipFormSet(data, instance=person, user=author)

        assert not formset.is_valid()
        errors = formset.forms[1].errors["team_name"]
        assert "уже указана" in " ".join(errors)

    def test_year_to_before_year_from_is_row_error(self):
        person = published_person()
        team = published_team()
        data = formset_data(
            [
                {
                    "team_name": team.full_name,
                    "year_from": 1998,
                    "year_to": 1994,
                }
            ]
        )

        formset = TeamMembershipFormSet(data, instance=person, user=person.created_by)

        assert not formset.is_valid()
        assert "year_to" in formset.forms[0].errors

    def test_year_out_of_range_is_row_error(self):
        person = published_person()
        team = published_team()
        future = timezone.now().year + 1
        data = formset_data(
            [
                {
                    "team_name": team.full_name,
                    "year_from": 1800,
                    "year_to": future,
                }
            ]
        )

        formset = TeamMembershipFormSet(data, instance=person, user=person.created_by)

        assert not formset.is_valid()
        assert "year_from" in formset.forms[0].errors
        assert "year_to" in formset.forms[0].errors

    def test_limit_counts_deleted_and_new_rows(self):
        person = published_person()
        author = person.created_by
        memberships = [
            TeamMembershipFactory(
                person=person, team=published_team(), year_from=2000 + index
            )
            for index in range(MAX_PERSON_MEMBERSHIPS)
        ]
        new_team = published_team()

        over_limit = formset_data(
            [
                {
                    "team_name": new_team.full_name,
                    "year_from": 1994,
                }
            ]
        )
        formset = TeamMembershipFormSet(over_limit, instance=person, user=author)
        assert not formset.is_valid()
        assert "максимум команд" in str(formset.non_form_errors())

        swapped = formset_data(
            [
                row_for(memberships[0], DELETE="on"),
                {
                    "team_name": new_team.full_name,
                    "year_from": 1994,
                },
            ],
            initial=1,
        )
        formset = TeamMembershipFormSet(swapped, instance=person, user=author)
        assert formset.is_valid(), formset.errors
        assert formset.save() == (1, 0, 1)

    def test_position_outside_list_is_shown_as_other(self):
        person = published_person()
        TeamMembershipFactory(person=person, position="неизвестное амплуа")

        formset = TeamMembershipFormSet(instance=person, user=person.created_by)
        form = formset.initial_forms[0]

        assert form.initial["position_choice"] == [POSITION_OTHER]
        assert form.initial["position_other"] == "неизвестное амплуа"

    def test_position_other_is_saved_as_text(self):
        person = published_person()
        membership = TeamMembershipFactory(
            person=person, team=published_team(), position="pitcher"
        )
        data = formset_data(
            [
                row_for(
                    membership,
                    position_choice=POSITION_OTHER,
                    position_other="капитан",
                )
            ],
            initial=1,
        )

        formset = TeamMembershipFormSet(data, instance=person, user=person.created_by)

        assert formset.is_valid(), formset.errors
        assert formset.save() == (0, 1, 0)
        membership.refresh_from_db()
        assert membership.position == "капитан"

    def add_row_with_position(self, person, **position_data):
        team = published_team()
        row = {
            "team_name": team.full_name,
            "team_id": team.pk,
            "year_from": 1994,
            "year_to": 1994,
            "role": Role.PLAYER,
            **position_data,
        }
        formset = TeamMembershipFormSet(
            formset_data([row]), instance=person, user=person.created_by
        )
        assert formset.is_valid(), formset.errors
        assert formset.save() == (1, 0, 0)
        membership = person.memberships.get()
        membership.refresh_from_db()
        return membership

    def test_two_positions_are_saved_as_comma_string(self):
        person = published_person()

        membership = self.add_row_with_position(
            person, position_choice=["pitcher", "3rd base"]
        )

        assert membership.position == "pitcher, 3rd base"

    def test_position_order_does_not_depend_on_clicks(self):
        person = published_person()

        membership = self.add_row_with_position(
            person, position_choice=["3rd base", "pitcher"]
        )

        assert membership.position == "pitcher, 3rd base"

    def test_duplicate_position_is_saved_once(self):
        person = published_person()

        membership = self.add_row_with_position(
            person, position_choice=["pitcher", "pitcher"]
        )

        assert membership.position == "pitcher"

    def test_known_position_goes_before_other_text(self):
        person = published_person()

        membership = self.add_row_with_position(
            person,
            position_choice=["pitcher", POSITION_OTHER],
            position_other="капитан",
        )

        assert membership.position == "pitcher, капитан"

    def test_other_without_text_adds_nothing(self):
        person = published_person()

        membership = self.add_row_with_position(
            person, position_choice=[POSITION_OTHER], position_other=""
        )

        assert membership.position == ""

    def test_comma_in_other_splits_positions(self):
        person = published_person()

        membership = self.add_row_with_position(
            person,
            position_choice=[POSITION_OTHER],
            position_other="капитан, ветеран",
        )

        assert membership.position == "капитан, ветеран"

    def test_position_spelling_is_canonical(self):
        person = published_person()
        membership = TeamMembershipFactory(
            person=person,
            team=published_team(),
            year_from=1994,
            position="Pitcher",
        )

        formset = TeamMembershipFormSet(instance=person, user=person.created_by)
        assert formset.initial_forms[0].initial["position_choice"] == ["pitcher"]

        data = formset_data([row_for(membership, year_to=1996)], initial=1)
        bound = TeamMembershipFormSet(data, instance=person, user=person.created_by)
        assert bound.is_valid(), bound.errors
        bound.save()
        membership.refresh_from_db()
        assert membership.position == "pitcher"

    def test_old_unknown_position_is_kept_on_save(self):
        person = published_person()
        membership = TeamMembershipFactory(
            person=person,
            team=published_team(),
            year_from=1994,
            position="неизвестное амплуа",
        )
        data = formset_data(
            [row_for(membership, year_to=1996)],
            initial=1,
        )

        formset = TeamMembershipFormSet(data, instance=person, user=person.created_by)

        assert formset.is_valid(), formset.errors
        assert formset.save() == (0, 1, 0)
        membership.refresh_from_db()
        assert membership.position == "неизвестное амплуа"

    def test_old_multi_position_is_shown_checked_and_saved_normalized(self):
        person = published_person()
        membership = TeamMembershipFactory(
            person=person,
            team=published_team(),
            year_from=1994,
            position="3rd base, pitcher",
        )

        formset = TeamMembershipFormSet(instance=person, user=person.created_by)
        form = formset.initial_forms[0]
        assert form.initial["position_choice"] == ["pitcher", "3rd base"]

        data = formset_data([row_for(membership, year_to=1996)], initial=1)
        bound = TeamMembershipFormSet(data, instance=person, user=person.created_by)
        assert bound.is_valid(), bound.errors
        assert bound.save() == (0, 1, 0)
        membership.refresh_from_db()
        assert membership.position == "pitcher, 3rd base"

    def test_create_team_link_keeps_next_with_photo(self):
        author = UserFactory()
        person = published_person(created_by=author)
        page_url = reverse("catalog:person_update", args=[person.slug]) + "?photo=5"
        form = TeamMembershipRowForm(
            {"team_name": "Неизвестная", "role": Role.PLAYER},
            person=person,
            user=author,
            can_edit=True,
            page_url=page_url,
        )

        assert not form.is_valid()
        assert form.unresolved == "Неизвестная"
        parts = urlsplit(form.create_team_url)
        query = parse_qs(parts.query)
        assert parts.path == reverse("catalog:team_create")
        assert query["name"] == ["Неизвестная"]
        assert query["next"] == [page_url]

    def test_contributor_gets_hint_instead_of_link(self):
        person = published_person()
        form = TeamMembershipRowForm(
            {"team_name": "Неизвестная"},
            person=person,
            user=UserFactory(),
            can_edit=False,
        )

        assert not form.is_valid()
        assert form.unresolved == "Неизвестная"
        assert form.create_team_url == ""
        assert "может указать" in form.contributor_team_hint

    def test_initial_team_fills_first_extra_row(self):
        person = published_person()
        team = published_team()
        formset = TeamMembershipFormSet(
            instance=person,
            user=person.created_by,
            extra_rows=1,
            initial=[{"team_name": team.full_name, "team_id": team.pk}],
        )

        extra = formset.extra_forms[0]
        assert extra.initial["team_name"] == team.full_name
        assert extra.initial["team_id"] == team.pk

    def test_contributor_options_only_photo_teams(self):
        person = published_person()
        photo_team = published_team(name="С фото")
        other_team = published_team(name="Без фото")
        photo = PhotoFactory(team=photo_team, year=1994)
        PhotoPersonFactory(photo=photo, person=person)

        contributor_formset = TeamMembershipFormSet(
            instance=person, user=UserFactory(), extra_rows=1
        )
        options = contributor_formset.extra_forms[0].team_options
        assert photo_team.full_name in options
        assert other_team.full_name not in options

        author_formset = TeamMembershipFormSet(
            instance=person, user=person.created_by, extra_rows=1
        )
        author_options = author_formset.extra_forms[0].team_options
        assert photo_team.full_name in author_options
        assert other_team.full_name in author_options


class TestCareerPositions:
    def test_model_positions_label_is_normalized(self):
        membership = TeamMembershipFactory(position="3rd base, pitcher")

        assert membership.positions_label == "pitcher, 3rd base"

    def test_membership_rows_merge_different_position_order(self):
        person = PersonFactory()
        team = TeamFactory()
        TeamMembershipFactory(
            person=person,
            team=team,
            year_from=2010,
            year_to=2010,
            position="3rd base, pitcher",
        )
        TeamMembershipFactory(
            person=person,
            team=team,
            year_from=2009,
            year_to=2009,
            position="pitcher, 3rd base",
        )

        entries = career_entries(person)
        rows = entries[0].membership_rows

        assert len(rows) == 1
        assert rows[0].position == "pitcher, 3rd base"

    def test_person_positions_deduplicates_memberships(self):
        person = PersonFactory()
        TeamMembershipFactory(person=person, year_from=2000, position="pitcher")
        TeamMembershipFactory(
            person=person, year_from=2001, position="pitcher, 3rd base"
        )
        TeamMembershipFactory(person=person, year_from=2002, position="catcher")

        assert person_positions(person.memberships.all()) == [
            "pitcher",
            "catcher",
            "3rd base",
        ]

    def test_positions_label_cuts_long_string(self):
        value = ", ".join(f"позиция номер {index}" for index in range(40))

        label = positions_label(value)

        assert len(label) <= MAX_POSITION_LENGTH
        assert label.startswith("позиция номер 0")
