"""Тесты публичного списка людей."""

import pytest

from apps.catalog.models import NameVisibility
from apps.catalog.person_list import public_people
from apps.core.models import Status
from tests.factories import PersonFactory

pytestmark = pytest.mark.django_db


class TestPublicPeopleOrder:
    def test_first_name_only_sorts_by_first_name_not_last_name(self):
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

        assert list(public_people()) == [only_name, full]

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
