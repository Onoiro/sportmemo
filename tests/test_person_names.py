"""Тесты вариантов имени: сервис `person_names.py` и форма `PersonNamesForm`.

Одно поле «через запятую» заменяет отдельную форму варианта: новые
варианты добавляются, существующие с их видом и примечанием не
перетираются, а снятие остаётся правом автора, модератора, владельца
и доверенного на опубликованном человеке.
"""

import pytest

from apps.catalog.models import NameKind, PersonName
from apps.catalog.person_forms import PersonNamesForm
from apps.catalog.person_names import (
    MAX_PERSON_NAMES,
    add_person_names,
    can_remove_name,
    new_name_values,
    remove_person_name,
    split_other_names,
)
from apps.core.models import Status
from tests.factories import (
    ModeratorFactory,
    PersonFactory,
    PersonNameFactory,
    UserFactory,
)

pytestmark = pytest.mark.django_db


def make_owner(person):
    owner = UserFactory()
    owner.person = person
    owner.save(update_fields=["person"])
    return owner


class TestSplitOtherNames:
    def test_comma_separated_values_are_trimmed(self):
        assert split_other_names(" Ваня ,  Петров,  ") == ["Ваня", "Петров"]

    def test_empty_value_gives_nothing(self):
        assert split_other_names("") == []
        assert split_other_names(None) == []

    def test_duplicates_are_dropped_case_insensitively(self):
        assert split_other_names("Ваня, ваня, ВАНЯ") == ["Ваня"]


class TestNewNameValues:
    def test_existing_variant_is_skipped(self):
        person = PersonFactory()
        PersonNameFactory(person=person, value="Ваня")
        assert new_name_values(person, ["ВАНЯ", "Петя"]) == ["Петя"]

    def test_full_name_is_skipped(self):
        person = PersonFactory(first_name="Иван", last_name="Смирнов")
        assert new_name_values(person, [person.full_name, "Ваня"]) == ["Ваня"]

    def test_duplicates_inside_input_are_skipped(self):
        person = PersonFactory()
        assert new_name_values(person, ["Ваня", "ваня"]) == ["Ваня"]


class TestAddPersonNames:
    def test_new_variants_get_default_kind_and_empty_note(self):
        person = PersonFactory()

        created = add_person_names(person, ["Ваня", "Петя"])

        assert [name.value for name in created] == ["Ваня", "Петя"]
        assert all(name.kind == NameKind.ALT_SPELLING for name in created)
        assert all(name.note == "" for name in created)

    def test_existing_kind_and_note_are_not_overwritten(self):
        person = PersonFactory()
        existing = PersonNameFactory(
            person=person, value="Ваня", kind=NameKind.NICKNAME, note="так звали"
        )

        add_person_names(person, ["Ваня", "Петя"])

        existing.refresh_from_db()
        assert existing.kind == NameKind.NICKNAME
        assert existing.note == "так звали"
        assert person.names.count() == 2

    def test_duplicate_and_full_name_create_nothing(self):
        person = PersonFactory(first_name="Иван", last_name="Смирнов")
        PersonNameFactory(person=person, value="Ваня")

        created = add_person_names(person, ["Ваня", person.full_name, "  "])

        assert created == []
        assert person.names.count() == 1

    def test_limit_stops_new_variants(self):
        person = PersonFactory()
        for index in range(MAX_PERSON_NAMES - 1):
            PersonNameFactory(person=person, value=f"Имя{index}")

        created = add_person_names(person, ["Первое", "Второе"])

        assert [name.value for name in created] == ["Первое"]
        assert person.names.count() == MAX_PERSON_NAMES

    def test_full_card_creates_nothing(self):
        person = PersonFactory()
        for index in range(MAX_PERSON_NAMES):
            PersonNameFactory(person=person, value=f"Имя{index}")

        assert add_person_names(person, ["Ещё"]) == []
        assert person.names.count() == MAX_PERSON_NAMES


class TestRemovePersonName:
    def test_own_variant_is_removed(self):
        person = PersonFactory()
        variant = PersonNameFactory(person=person)

        assert remove_person_name(person, variant)
        assert not person.names.exists()

    def test_foreign_variant_is_not_removed(self):
        person = PersonFactory()
        other = PersonNameFactory()

        assert not remove_person_name(person, other)
        assert PersonName.objects.filter(pk=other.pk).exists()


class TestCanRemoveName:
    def test_stranger_and_anonymous_cannot_remove(self):
        person = PersonFactory(status=Status.PUBLISHED)
        assert not can_remove_name(None, person)
        assert not can_remove_name(UserFactory(), person)

    def test_author_and_moderator_can_remove(self):
        author = UserFactory()
        person = PersonFactory(created_by=author)
        assert can_remove_name(author, person)
        assert can_remove_name(ModeratorFactory(), person)

    def test_owner_can_remove(self):
        person = PersonFactory()
        assert can_remove_name(make_owner(person), person)

    def test_trusted_can_remove_only_on_published(self):
        trusted = UserFactory(is_trusted=True)
        assert not can_remove_name(trusted, PersonFactory(status=Status.DRAFT))
        assert can_remove_name(trusted, PersonFactory(status=Status.PUBLISHED))

    def test_trusted_cannot_remove_on_published_with_live_owner(self):
        trusted = UserFactory(is_trusted=True)
        person = PersonFactory(status=Status.PUBLISHED)
        make_owner(person)
        assert not can_remove_name(trusted, person)


class TestPersonNamesForm:
    def test_empty_field_adds_nothing(self):
        person = PersonFactory()
        form = PersonNamesForm(
            {"other_names": " , "}, person=person, user=UserFactory()
        )

        assert form.is_valid()
        form.save()

        assert not person.names.exists()

    def test_values_are_added_through_comma(self):
        person = PersonFactory()
        form = PersonNamesForm(
            {"other_names": "Ваня, Петя, ваня"},
            person=person,
            user=UserFactory(),
        )

        assert form.is_valid()
        form.save()

        assert sorted(person.names.values_list("value", flat=True)) == [
            "Ваня",
            "Петя",
        ]
        assert form.has_changes

    def test_limit_error_belongs_to_the_field(self):
        person = PersonFactory()
        for index in range(MAX_PERSON_NAMES - 1):
            PersonNameFactory(person=person, value=f"Имя{index}")
        form = PersonNamesForm(
            {"other_names": "Первое, Второе"},
            person=person,
            user=UserFactory(),
        )

        assert not form.is_valid()
        assert form.errors["other_names"]
        assert not person.names.filter(value="Первое").exists()

    def test_contributor_gets_no_remove_checkboxes(self):
        person = PersonFactory(status=Status.PUBLISHED)
        PersonNameFactory(person=person, value="Ваня")
        form = PersonNamesForm(person=person, user=UserFactory())

        assert not any(name.startswith("remove_") for name in form.fields)

    def test_author_gets_remove_checkbox_per_variant(self):
        author = UserFactory()
        person = PersonFactory(created_by=author)
        variant = PersonNameFactory(person=person, value="Ваня")
        form = PersonNamesForm(person=person, user=author)

        field_name = f"remove_{variant.pk}"
        assert field_name in form.fields
        assert form.fields[field_name].label == "Ваня"

    def test_author_removes_checked_variant(self):
        author = UserFactory()
        person = PersonFactory(created_by=author)
        variant = PersonNameFactory(person=person, value="Ваня")
        form = PersonNamesForm(
            {f"remove_{variant.pk}": "on"},
            person=person,
            user=author,
        )

        assert form.is_valid()
        form.save()

        assert not person.names.exists()
        assert form.has_changes

    def test_contributor_post_cannot_remove_variant(self):
        person = PersonFactory(status=Status.PUBLISHED)
        variant = PersonNameFactory(person=person, value="Ваня")
        form = PersonNamesForm(
            {f"remove_{variant.pk}": "on"},
            person=person,
            user=UserFactory(),
        )

        assert form.is_valid()
        form.save()

        assert person.names.filter(pk=variant.pk).exists()

    def test_foreign_pk_in_post_does_not_remove_variant(self):
        author = UserFactory()
        person = PersonFactory(created_by=author)
        foreign = PersonNameFactory(value="Чужое")
        form = PersonNamesForm(
            {f"remove_{foreign.pk}": "on"},
            person=person,
            user=author,
        )

        assert form.is_valid()
        form.save()

        assert PersonName.objects.filter(pk=foreign.pk).exists()

    def test_saving_new_names_keeps_existing_note(self):
        author = UserFactory()
        person = PersonFactory(created_by=author)
        existing = PersonNameFactory(
            person=person, value="Ваня", kind=NameKind.NICKNAME, note="так звали"
        )
        form = PersonNamesForm(
            {"other_names": "Ваня, Петя"},
            person=person,
            user=author,
        )

        assert form.is_valid()
        form.save()

        existing.refresh_from_db()
        assert existing.kind == NameKind.NICKNAME
        assert existing.note == "так звали"
        assert person.names.filter(value="Петя").exists()
