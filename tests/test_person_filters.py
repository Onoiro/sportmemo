"""Тесты фильтров публичного списка людей.

Проверяем смысл, а не вёрстку: какие люди попадают в выдачу по команде,
событию и году, откуда берутся варианты справочников, как работает
сортировка и что происходит с невалидным параметром.
"""

import html as html_module
import re
from urllib.parse import urlencode

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from apps.catalog.filters import (
    person_event_choices,
    person_filters,
    person_team_choices,
    person_year_choices,
)
from apps.catalog.models import EventTeam, NameVisibility
from apps.catalog.person_list import (
    PERSON_SORT_CHOICES,
    filter_by_event,
    filter_by_team,
    filter_by_year,
    person_years,
    person_years_map,
    public_people,
)
from apps.core.models import Status
from apps.photos.models import PhotoTeam
from tests.factories import (
    EventFactory,
    PersonFactory,
    PhotoFactory,
    PhotoPersonFactory,
    TeamFactory,
    TeamMembershipFactory,
)

pytestmark = pytest.mark.django_db


def published_person(**kwargs):
    kwargs.setdefault("status", Status.PUBLISHED)
    return PersonFactory(**kwargs)


def published_team(**kwargs):
    kwargs.setdefault("status", Status.PUBLISHED)
    return TeamFactory(**kwargs)


def published_event(**kwargs):
    kwargs.setdefault("status", Status.PUBLISHED)
    return EventFactory(**kwargs)


def listed_pks(response):
    return [person.pk for person in response.context["page_obj"].object_list]


def canonical_href(html):
    match = re.search(r'<link rel="canonical" href="([^"]*)"', html)
    return html_module.unescape(match.group(1)) if match else None


def robots_content(html):
    match = re.search(r'<meta name="robots" content="([^"]*)"', html)
    return match.group(1) if match else None


def option_values(choices):
    return [value for value, _ in choices]


# --- справочники --------------------------------------------------------


class TestTeamChoices:
    def test_team_from_membership_is_listed(self):
        team = published_team(name="Вымпел")
        person = published_person()
        TeamMembershipFactory(team=team, person=person)

        assert option_values(person_team_choices()) == [str(team.pk)]

    def test_team_from_main_photo_is_listed(self):
        team = published_team(name="Вымпел")
        person = published_person()
        PhotoPersonFactory(photo=PhotoFactory(team=team), person=person)

        assert option_values(person_team_choices()) == [str(team.pk)]

    def test_extra_photo_team_without_link_is_not_listed(self):
        team = published_team(name="Акулы")
        person = published_person()
        photo = PhotoFactory()
        PhotoTeam.objects.create(photo=photo, team=team)
        PhotoPersonFactory(photo=photo, person=person)

        assert person_team_choices() == []

    def test_extra_photo_team_chosen_on_link_is_listed(self):
        team = published_team(name="Акулы")
        person = published_person()
        photo = PhotoFactory()
        PhotoTeam.objects.create(photo=photo, team=team)
        PhotoPersonFactory(photo=photo, person=person, team=team)

        assert option_values(person_team_choices()) == [str(team.pk)]

    def test_unpublished_teams_are_not_listed(self):
        draft = published_team(name="Черновик", status=Status.DRAFT)
        hidden = published_team(name="Скрытая", status=Status.HIDDEN)
        deleted = published_team(name="Удалённая")
        deleted.soft_delete()
        canon = published_team(name="Канон")
        merged = published_team(name="Слитая")
        person = published_person()
        for team in (draft, hidden, deleted, merged):
            TeamMembershipFactory(team=team, person=person)
        merged.merge_into(canon)

        assert option_values(person_team_choices()) == [str(canon.pk)]

    @pytest.mark.parametrize("status", [Status.DRAFT, Status.HIDDEN, Status.REJECTED])
    def test_team_with_only_unpublished_person_is_not_listed(self, status):
        team = published_team(name="Вымпел")
        person = PersonFactory(status=status)
        TeamMembershipFactory(team=team, person=person)

        assert person_team_choices() == []


class TestEventChoices:
    def test_event_with_visible_person_on_visible_photo_is_listed(self):
        event = published_event(name="Кубок", year=1994)
        person = published_person()
        PhotoPersonFactory(photo=PhotoFactory(event=event), person=person)

        assert option_values(person_event_choices()) == [str(event.pk)]

    def test_event_with_only_event_team_is_not_listed(self):
        event = published_event(name="Кубок", year=1994)
        team = published_team()
        EventTeam.objects.create(event=event, team=team)
        person = published_person()
        TeamMembershipFactory(team=team, person=person)

        assert person_event_choices() == []

    def test_unpublished_event_is_not_listed(self):
        event = published_event(name="Черновик", year=1994, status=Status.DRAFT)
        person = published_person()
        PhotoPersonFactory(photo=PhotoFactory(event=event), person=person)

        assert person_event_choices() == []


class TestYearChoices:
    def test_year_from_visible_photo_is_listed(self):
        person = published_person()
        PhotoPersonFactory(photo=PhotoFactory(year=1994), person=person)

        assert option_values(person_year_choices()) == ["1994"]

    def test_years_from_membership_range(self):
        team = published_team()
        person = published_person()
        TeamMembershipFactory(team=team, person=person, year_from=1992, year_to=1994)

        assert option_values(person_year_choices()) == ["1994", "1993", "1992"]

    def test_single_membership_year(self):
        team = published_team()
        person = published_person()
        TeamMembershipFactory(team=team, person=person, year_from=1990, year_to=None)

        assert option_values(person_year_choices()) == ["1990"]

    def test_open_membership_ends_at_team_fallback_year(self):
        team = published_team()
        person = published_person()
        TeamMembershipFactory(team=team, person=person, year_from=1990, year_to=None)
        other = published_person()
        TeamMembershipFactory(team=team, person=other, year_from=1993, year_to=1995)

        years = option_values(person_year_choices())

        assert "1990" in years
        assert "1995" in years

    def test_membership_with_only_year_to_gives_one_year(self):
        team = published_team()
        person = published_person()
        TeamMembershipFactory(team=team, person=person, year_from=None, year_to=1992)

        assert option_values(person_year_choices()) == ["1992"]

    def test_unpublished_photos_do_not_create_years(self):
        person = published_person()
        draft = PhotoFactory(year=1995, status=Status.DRAFT)
        deleted = PhotoFactory(year=1996)
        deleted.soft_delete()
        merged = PhotoFactory(year=1997)
        merged.merge_into(PhotoFactory(year=1994))
        PhotoPersonFactory(photo=draft, person=person)
        PhotoPersonFactory(photo=deleted, person=person)
        PhotoPersonFactory(photo=merged, person=person)

        assert "1995" not in person_years()
        assert "1996" not in person_years()
        assert "1997" not in person_years()

    def test_draft_person_does_not_create_years(self):
        team = published_team()
        draft = PersonFactory(status=Status.DRAFT)
        TeamMembershipFactory(team=team, person=draft, year_from=1980, year_to=1981)

        assert person_years() == []


# --- фильтр по команде --------------------------------------------------


class TestTeamFilter:
    def test_finds_by_membership(self, client):
        team = published_team()
        member = published_person()
        TeamMembershipFactory(team=team, person=member)
        published_person()

        response = client.get(reverse("catalog:person_list"), {"team": team.pk})

        assert listed_pks(response) == [member.pk]

    def test_finds_by_main_photo_team(self, client):
        team = published_team()
        person = published_person()
        PhotoPersonFactory(photo=PhotoFactory(team=team), person=person)
        published_person()

        response = client.get(reverse("catalog:person_list"), {"team": team.pk})

        assert listed_pks(response) == [person.pk]

    def test_extra_photo_team_does_not_match_by_itself(self):
        team = published_team()
        person = published_person()
        photo = PhotoFactory()
        PhotoTeam.objects.create(photo=photo, team=team)
        PhotoPersonFactory(photo=photo, person=person)

        pks = set(filter_by_team(public_people(), team.pk).values_list("pk", flat=True))

        assert pks == set()

    def test_link_without_team_matches_only_main_team(self, client):
        main = published_team()
        extra = published_team()
        main_person = published_person()
        extra_person = published_person()
        photo = PhotoFactory(team=main)
        PhotoTeam.objects.create(photo=photo, team=extra)
        PhotoPersonFactory(photo=photo, person=main_person)
        PhotoPersonFactory(photo=photo, person=extra_person, team=extra)

        main_response = client.get(reverse("catalog:person_list"), {"team": main.pk})
        extra_response = client.get(reverse("catalog:person_list"), {"team": extra.pk})

        assert listed_pks(main_response) == [main_person.pk]
        assert listed_pks(extra_response) == [extra_person.pk]

    def test_both_links_do_not_duplicate_person(self, client):
        team = published_team()
        person = published_person()
        TeamMembershipFactory(team=team, person=person)
        PhotoPersonFactory(photo=PhotoFactory(team=team), person=person)

        response = client.get(reverse("catalog:person_list"), {"team": team.pk})

        assert listed_pks(response) == [person.pk]

    def test_photo_without_person_and_other_person_do_not_match(self, client):
        team = published_team()
        other = published_person()
        unrelated = published_person()
        PhotoFactory(team=team)
        PhotoPersonFactory(photo=PhotoFactory(team=team), person=other)

        response = client.get(reverse("catalog:person_list"), {"team": team.pk})

        assert unrelated.pk not in listed_pks(response)
        assert listed_pks(response) == [other.pk]

    def test_draft_and_deleted_photos_do_not_match(self, client):
        team = published_team()
        visible = published_person()
        draft_person = published_person()
        deleted_person = published_person()
        PhotoPersonFactory(photo=PhotoFactory(team=team), person=visible)
        PhotoPersonFactory(
            photo=PhotoFactory(team=team, status=Status.DRAFT),
            person=draft_person,
        )
        deleted = PhotoFactory(team=team)
        deleted.soft_delete()
        PhotoPersonFactory(photo=deleted, person=deleted_person)

        response = client.get(reverse("catalog:person_list"), {"team": team.pk})

        assert listed_pks(response) == [visible.pk]

    def test_direct_filter_ignores_other_teams(self):
        team = published_team()
        other = published_team()
        inside = published_person()
        outside = published_person()
        TeamMembershipFactory(team=team, person=inside)
        TeamMembershipFactory(team=other, person=outside)

        pks = set(filter_by_team(public_people(), team.pk).values_list("pk", flat=True))

        assert pks == {inside.pk}


# --- фильтр по событию --------------------------------------------------


class TestEventFilter:
    def test_finds_person_on_event_photo(self, client):
        event = published_event(year=1994)
        person = published_person()
        PhotoPersonFactory(photo=PhotoFactory(event=event), person=person)
        published_person()

        response = client.get(reverse("catalog:person_list"), {"event": event.pk})

        assert listed_pks(response) == [person.pk]

    def test_event_team_members_without_photo_do_not_match(self):
        event = published_event(year=1994)
        team = published_team()
        EventTeam.objects.create(event=event, team=team)
        person = published_person()
        TeamMembershipFactory(team=team, person=person)

        pks = list(
            filter_by_event(public_people(), event.pk).values_list("pk", flat=True)
        )

        assert pks == []

    def test_draft_and_deleted_event_photos_do_not_match(self, client):
        event = published_event(year=1994)
        visible = published_person()
        draft_person = published_person()
        deleted_person = published_person()
        PhotoPersonFactory(photo=PhotoFactory(event=event), person=visible)
        PhotoPersonFactory(
            photo=PhotoFactory(event=event, status=Status.DRAFT),
            person=draft_person,
        )
        deleted = PhotoFactory(event=event)
        deleted.soft_delete()
        PhotoPersonFactory(photo=deleted, person=deleted_person)

        response = client.get(reverse("catalog:person_list"), {"event": event.pk})

        assert listed_pks(response) == [visible.pk]


# --- фильтр по году -----------------------------------------------------


class TestYearFilter:
    def test_finds_person_by_photo_year(self, client):
        person = published_person()
        PhotoPersonFactory(photo=PhotoFactory(year=1994), person=person)
        published_person()

        response = client.get(reverse("catalog:person_list"), {"year": "1994"})

        assert listed_pks(response) == [person.pk]

    @pytest.mark.parametrize("year", [1992, 1993, 1994])
    def test_membership_range_covers_start_middle_end(self, client, year):
        team = published_team()
        person = published_person()
        TeamMembershipFactory(team=team, person=person, year_from=1992, year_to=1994)

        response = client.get(reverse("catalog:person_list"), {"year": str(year)})

        assert listed_pks(response) == [person.pk]

    def test_open_period_uses_team_fallback_year(self, client):
        team = published_team()
        person = published_person()
        TeamMembershipFactory(team=team, person=person, year_from=1990, year_to=None)
        other = published_person()
        TeamMembershipFactory(team=team, person=other, year_from=1993, year_to=1995)

        response = client.get(reverse("catalog:person_list"), {"year": "1995"})

        assert person.pk in listed_pks(response)
        assert other.pk in listed_pks(response)

    def test_membership_with_only_year_to(self, client):
        team = published_team()
        person = published_person()
        TeamMembershipFactory(team=team, person=person, year_from=None, year_to=1992)

        response = client.get(reverse("catalog:person_list"), {"year": "1992"})

        assert listed_pks(response) == [person.pk]

    def test_year_outside_range_does_not_match(self):
        team = published_team()
        person = published_person()
        TeamMembershipFactory(team=team, person=person, year_from=1992, year_to=1994)

        pks = set(filter_by_year(public_people(), 1990).values_list("pk", flat=True))

        assert pks == set()

    def test_unpublished_photos_are_not_counted(self):
        person = published_person()
        draft = PhotoFactory(year=1995, status=Status.DRAFT)
        deleted = PhotoFactory(year=1996)
        deleted.soft_delete()
        merged = PhotoFactory(year=1997)
        merged.merge_into(PhotoFactory(year=1994))
        PhotoPersonFactory(photo=draft, person=person)
        PhotoPersonFactory(photo=deleted, person=person)
        PhotoPersonFactory(photo=merged, person=person)

        years = person_years_map().get(person.pk, set())

        assert 1995 not in years
        assert 1996 not in years
        assert 1997 not in years

    def test_draft_person_membership_is_not_counted(self):
        team = published_team()
        draft = PersonFactory(status=Status.DRAFT)
        TeamMembershipFactory(team=team, person=draft, year_from=1980, year_to=1981)

        assert draft.pk not in person_years_map()


# --- комбинации ---------------------------------------------------------


class TestCombinedFilters:
    def test_team_and_year(self, client):
        team = published_team()
        match = published_person()
        wrong_year = published_person()
        PhotoPersonFactory(photo=PhotoFactory(team=team, year=1994), person=match)
        PhotoPersonFactory(photo=PhotoFactory(team=team, year=1995), person=wrong_year)

        response = client.get(
            reverse("catalog:person_list"), {"team": team.pk, "year": "1994"}
        )

        assert listed_pks(response) == [match.pk]

    def test_team_and_event(self, client):
        team = published_team()
        event = published_event(year=1994)
        match = published_person()
        wrong_event = published_person()
        PhotoPersonFactory(photo=PhotoFactory(team=team, event=event), person=match)
        PhotoPersonFactory(
            photo=PhotoFactory(team=team, event=published_event()), person=wrong_event
        )

        response = client.get(
            reverse("catalog:person_list"),
            {"team": team.pk, "event": event.pk},
        )

        assert listed_pks(response) == [match.pk]


# --- сортировка ---------------------------------------------------------


class TestPersonSort:
    def test_default_sort_is_by_surname(self, client):
        published_person(first_name="Яна", last_name="Яковлева")
        published_person(first_name="Алла", last_name="Абрамова")

        response = client.get(reverse("catalog:person_list"))

        names = [p.first_name for p in response.context["page_obj"].object_list]
        assert names == ["Алла", "Яна"]

    def test_surname_desc_reverses_order(self, client):
        published_person(first_name="Яна", last_name="Яковлева")
        published_person(first_name="Алла", last_name="Абрамова")

        response = client.get(reverse("catalog:person_list"), {"sort": "surname_desc"})

        names = [p.first_name for p in response.context["page_obj"].object_list]
        assert names == ["Яна", "Алла"]

    def test_first_name_only_sorts_by_last_name_initial(self, client):
        published_person(
            first_name="Яна",
            last_name="Абрамова",
            name_visibility=NameVisibility.FULL,
        )
        published_person(
            first_name="Аарон",
            last_name="Яковлева",
            name_visibility=NameVisibility.FIRST_NAME_ONLY,
        )

        response = client.get(reverse("catalog:person_list"))

        names = [p.first_name for p in response.context["page_obj"].object_list]
        assert names == ["Яна", "Аарон"]

    def test_first_name_only_with_same_initial_sorts_by_first_name(self, client):
        published_person(
            first_name="Борис",
            last_name="Яковлева",
            name_visibility=NameVisibility.FIRST_NAME_ONLY,
        )
        published_person(
            first_name="Аарон",
            last_name="Яблокова",
            name_visibility=NameVisibility.FIRST_NAME_ONLY,
        )

        response = client.get(reverse("catalog:person_list"))

        names = [p.first_name for p in response.context["page_obj"].object_list]
        assert names == ["Аарон", "Борис"]

    @pytest.mark.parametrize("sort", [value for value, _ in PERSON_SORT_CHOICES])
    def test_hidden_person_is_last(self, client, sort):
        published_person(first_name="Яя", last_name="Яковлев")
        hidden = published_person(
            first_name="Аарон",
            last_name="Абрамов",
            name_visibility=NameVisibility.HIDDEN,
        )

        response = client.get(reverse("catalog:person_list"), {"sort": sort})

        assert listed_pks(response)[-1] == hidden.pk

    def test_birth_asc_puts_older_first_and_empty_last(self, client):
        young = published_person(last_name="Абрамов", birth_year=2000)
        old = published_person(last_name="Яковлев", birth_year=1970)
        unknown = published_person(last_name="Борисов", birth_year=None)

        response = client.get(reverse("catalog:person_list"), {"sort": "birth_asc"})

        assert listed_pks(response) == [old.pk, young.pk, unknown.pk]

    def test_birth_desc_puts_younger_first_and_empty_last(self, client):
        young = published_person(last_name="Абрамов", birth_year=2000)
        old = published_person(last_name="Яковлев", birth_year=1970)
        unknown = published_person(last_name="Борисов", birth_year=None)

        response = client.get(reverse("catalog:person_list"), {"sort": "birth_desc"})

        assert listed_pks(response) == [young.pk, old.pk, unknown.pk]

    def test_equal_birth_year_sorts_by_surname(self, client):
        second = published_person(
            first_name="Яна", last_name="Яковлева", birth_year=1990
        )
        first = published_person(
            first_name="Алла", last_name="Абрамова", birth_year=1990
        )

        response = client.get(reverse("catalog:person_list"), {"sort": "birth_asc"})

        assert listed_pks(response) == [first.pk, second.pk]

    def test_photos_desc_counts_only_visible_photos(self, client):
        few = published_person(first_name="Алла", last_name="Абрамова")
        many = published_person(first_name="Яна", last_name="Яковлева")
        PhotoPersonFactory(photo=PhotoFactory(), person=few)
        PhotoPersonFactory(photo=PhotoFactory(), person=few)
        PhotoPersonFactory(photo=PhotoFactory(status=Status.DRAFT), person=few)
        deleted = PhotoFactory()
        deleted.soft_delete()
        PhotoPersonFactory(photo=deleted, person=few)
        PhotoPersonFactory(photo=PhotoFactory(), person=many)
        PhotoPersonFactory(photo=PhotoFactory(), person=many)
        PhotoPersonFactory(photo=PhotoFactory(), person=many)

        response = client.get(reverse("catalog:person_list"), {"sort": "photos_desc"})

        assert listed_pks(response) == [many.pk, few.pk]

    def test_photos_asc_puts_fewer_first(self, client):
        few = published_person(first_name="Алла", last_name="Абрамова")
        many = published_person(first_name="Яна", last_name="Яковлева")
        PhotoPersonFactory(photo=PhotoFactory(), person=few)
        for _ in range(3):
            PhotoPersonFactory(photo=PhotoFactory(), person=many)

        response = client.get(reverse("catalog:person_list"), {"sort": "photos_asc"})

        assert listed_pks(response) == [few.pk, many.pk]

    def test_equal_photo_count_sorts_by_name(self, client):
        second = published_person(first_name="Яна", last_name="Яковлева")
        first = published_person(first_name="Алла", last_name="Абрамова")
        for person in (first, second):
            PhotoPersonFactory(photo=PhotoFactory(), person=person)

        response = client.get(reverse("catalog:person_list"), {"sort": "photos_desc"})

        assert listed_pks(response) == [first.pk, second.pk]

    def test_recent_puts_newest_first(self, client):
        from datetime import timedelta

        from django.utils import timezone

        from apps.catalog.models import Person

        old = published_person(last_name="Абрамов")
        new = published_person(last_name="Яковлев")
        now = timezone.now()
        Person.objects.filter(pk=old.pk).update(created_at=now - timedelta(days=5))
        Person.objects.filter(pk=new.pk).update(created_at=now)

        response = client.get(reverse("catalog:person_list"), {"sort": "recent"})

        assert listed_pks(response) == [new.pk, old.pk]

    def test_old_sort_values_are_aliases(self, client):
        first = published_person(first_name="Алла", last_name="Абрамова")
        second = published_person(first_name="Яна", last_name="Яковлева")
        PhotoPersonFactory(photo=PhotoFactory(), person=first)
        PhotoPersonFactory(photo=PhotoFactory(), person=second)
        PhotoPersonFactory(photo=PhotoFactory(), person=second)

        by_name = client.get(reverse("catalog:person_list"), {"sort": "name"})
        by_photos = client.get(reverse("catalog:person_list"), {"sort": "photos"})

        assert listed_pks(by_name) == [first.pk, second.pk]
        assert listed_pks(by_photos) == [second.pk, first.pk]
        assert by_photos.context["filters"].sort.selected == "photos_desc"

    def test_unknown_sort_falls_back_to_surname_asc(self, client):
        published_person(first_name="Яна", last_name="Яковлева")
        published_person(first_name="Алла", last_name="Абрамова")

        response = client.get(reverse("catalog:person_list"), {"sort": "photos_total"})

        names = [p.first_name for p in response.context["page_obj"].object_list]
        assert names == ["Алла", "Яна"]

    def test_sort_is_not_an_active_filter(self, client):
        published_person()

        response = client.get(reverse("catalog:person_list"), {"sort": "photos_desc"})

        assert response.context["filters"].has_active is False

    def test_reset_url_keeps_sort(self, client):
        published_person()

        response = client.get(reverse("catalog:person_list"), {"sort": "photos_desc"})

        assert response.context["filters"].reset_url == (
            f"{reverse('catalog:person_list')}?sort=photos_desc"
        )

    def test_reset_url_drops_default_sort(self, client):
        published_person()

        response = client.get(reverse("catalog:person_list"), {"sort": "name"})

        assert response.context["filters"].reset_url == reverse("catalog:person_list")


# --- невалидные параметры -----------------------------------------------


class TestInvalidParams:
    @pytest.mark.parametrize(
        ("name", "value"),
        [
            ("team", "abc"),
            ("team", "99999"),
            ("event", "abc"),
            ("year", "abc"),
            ("year", "9999"),
        ],
    )
    def test_broken_values_are_ignored(self, client, name, value):
        person = published_person()

        response = client.get(reverse("catalog:person_list"), {name: value})

        assert response.status_code == 200
        assert listed_pks(response) == [person.pk]
        assert response.context["filters"].has_active is False

    def test_draft_team_is_ignored(self, client):
        draft = published_team(status=Status.DRAFT)
        person = published_person()
        TeamMembershipFactory(team=draft, person=person)

        response = client.get(reverse("catalog:person_list"), {"team": draft.pk})

        assert response.context["filters"].has_active is False
        assert listed_pks(response) == [person.pk]


# --- canonical и индексация ---------------------------------------------


class TestCanonical:
    def test_canonical_keeps_valid_filters(self, client):
        team = published_team()
        person = published_person()
        PhotoPersonFactory(photo=PhotoFactory(team=team, year=1994), person=person)

        html = client.get(
            reverse("catalog:person_list"),
            {"team": team.pk, "year": "1994"},
        ).content.decode()

        query = urlencode({"team": str(team.pk), "year": "1994"})
        assert canonical_href(html) == (f"http://testserver/people/?{query}")

    def test_canonical_drops_junk_and_page(self, client):
        team = published_team()
        person = published_person()
        TeamMembershipFactory(team=team, person=person)

        html = client.get(
            reverse("catalog:person_list"),
            {
                "team": team.pk,
                "foo": "bar",
                "page": 2,
                "sort": "photos_total",
            },
        ).content.decode()

        expected = f"http://testserver/people/?{urlencode({'team': str(team.pk)})}"
        assert canonical_href(html) == expected

    def test_canonical_uses_normalized_sort_alias(self, client):
        published_person()

        html = client.get(
            reverse("catalog:person_list"), {"sort": "photos"}
        ).content.decode()

        expected = f"http://testserver/people/?{urlencode({'sort': 'photos_desc'})}"
        assert canonical_href(html) == expected

    def test_second_page_is_noindex(self, client):
        for _ in range(25):
            person = published_person()
            PhotoPersonFactory(photo=PhotoFactory(year=1994), person=person)

        html = client.get(
            reverse("catalog:person_list"), {"year": "1994", "page": 2}
        ).content.decode()

        assert robots_content(html) == "noindex, follow"


# --- панель и пустые состояния ------------------------------------------


class TestPanelAndEmpty:
    def test_panel_fields_and_form(self, client):
        team = published_team()
        event = published_event(year=1994)
        person = published_person()
        PhotoPersonFactory(
            photo=PhotoFactory(team=team, event=event, year=1994), person=person
        )

        response = client.get(reverse("catalog:person_list"))
        panel = response.context["filters"]
        fields = {field.name: field for field in panel.fields}
        html = response.content.decode()

        assert set(fields) == {"team", "event", "year"}
        assert panel.sort.name == "sort"
        assert 'method="get"' in html
        assert 'name="team"' in html
        assert 'name="event"' in html
        assert 'name="year"' in html
        assert 'name="sort"' in html

    def test_selected_values_are_marked(self, client):
        team = published_team()
        person = published_person()
        PhotoPersonFactory(photo=PhotoFactory(team=team, year=1994), person=person)

        response = client.get(
            reverse("catalog:person_list"),
            {"team": team.pk, "year": "1994", "sort": "photos_desc"},
        )
        panel = response.context["filters"]
        fields = {field.name: field for field in panel.fields}

        assert fields["team"].selected == str(team.pk)
        assert fields["year"].selected == "1994"
        assert panel.sort.selected == "photos_desc"

    def test_empty_result_with_active_filters(self, client):
        team_a = published_team()
        team_b = published_team()
        person_a = published_person()
        person_b = published_person()
        PhotoPersonFactory(photo=PhotoFactory(team=team_a, year=1994), person=person_a)
        PhotoPersonFactory(photo=PhotoFactory(team=team_b, year=1995), person=person_b)

        html = client.get(
            reverse("catalog:person_list"),
            {"team": team_a.pk, "year": "1995"},
        ).content.decode()

        assert "Ничего не найдено" in html
        assert "В архиве пока нет людей" not in html
        assert "Сбросить фильтры и искать по всему списку людей" in html

    def test_empty_archive_message(self, client):
        html = client.get(reverse("catalog:person_list")).content.decode()

        assert "В архиве пока нет людей" in html
        assert "Ничего не найдено" not in html


# --- мобильный фильтр-бар -----------------------------------------------


class TestMobileFilterBar:
    def test_people_panel_is_collapsible(self, client):
        response = client.get(reverse("catalog:person_list"))
        html = response.content.decode()

        assert response.context["filters"].collapsible is True
        assert '<details class="filter-bar__more">' in html
        assert "Фильтры (0)" in html

    def test_summary_shows_number_of_selected_filters(self, client):
        team = published_team()
        person = published_person()
        PhotoPersonFactory(photo=PhotoFactory(team=team, year=1994), person=person)

        html = client.get(
            reverse("catalog:person_list"), {"team": team.pk, "year": "1994"}
        ).content.decode()

        assert "Фильтры (2)" in html

    def test_summary_ignores_sort(self, client):
        published_person()

        html = client.get(
            reverse("catalog:person_list"), {"sort": "photos_desc"}
        ).content.decode()

        assert "Фильтры (0)" in html

    def test_search_and_sort_stay_outside_details(self, client):
        html = client.get(reverse("catalog:person_list")).content.decode()
        start = html.index('<details class="filter-bar__more">')
        end = html.index("</details>")

        assert html.index('name="q"') < start
        assert start < html.index('name="team"') < end
        assert start < html.index('name="event"') < end
        assert start < html.index('name="year"') < end
        assert html.index('name="sort"') > end


# --- число запросов -----------------------------------------------------


class TestQueryCount:
    def test_query_count_does_not_grow_with_people(self, client):
        team = published_team()
        first = published_person()
        TeamMembershipFactory(team=team, person=first, year_from=1994)
        PhotoPersonFactory(photo=PhotoFactory(team=team, year=1994), person=first)
        params = {"team": team.pk, "year": "1994", "sort": "photos"}
        with CaptureQueriesContext(connection) as one:
            client.get(reverse("catalog:person_list"), params)

        for _ in range(19):
            person = published_person()
            TeamMembershipFactory(team=team, person=person, year_from=1994)
            PhotoPersonFactory(photo=PhotoFactory(team=team, year=1994), person=person)

        with CaptureQueriesContext(connection) as many:
            client.get(reverse("catalog:person_list"), params)

        assert len(many) == len(one)


# --- прямое обращение к фильтру -----------------------------------------


def test_person_filters_returns_normalized_query():
    from django.test import RequestFactory

    team = published_team()
    person = published_person()
    TeamMembershipFactory(team=team, person=person)

    request = RequestFactory().get(
        "/people/", {"team": team.pk, "junk": "x", "sort": "bogus"}
    )
    filters = person_filters(request)

    assert filters.query.dict() == {"team": str(team.pk)}
    assert filters.queryset.count() == 1


def test_photo_person_without_person_is_not_listed():
    """Фото без отметки не создаёт связей и не ломает фильтр."""
    team = published_team()
    PhotoFactory(team=team)
    person = published_person()

    assert (
        list(filter_by_team(public_people(), team.pk).values_list("pk", flat=True))
        == []
    )
    assert person.pk not in set(
        filter_by_team(public_people(), team.pk).values_list("pk", flat=True)
    )
