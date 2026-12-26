"""Кандидаты и резолв людей на фото.

Правило видимости одно на подсказку и на резолв: подсказка не должна
предлагать человека, которого резолв потом не найдёт. Приватность имени
проверяется отдельно — скрытая фамилия не участвует в поиске, а скрытый
человек не показывается вовсе.
"""

from datetime import date

import pytest
from django.urls import reverse

from apps.catalog.models import NameKind, NameVisibility, Person, PersonName
from apps.catalog.person_forms import PersonCreateForm
from apps.core.models import Status
from apps.photos.forms import PhotoPersonEditForm, PhotoPersonForm
from apps.photos.models import Photo, PhotoPerson, PhotoPersonRole, PhotoTeam
from apps.photos.people import (
    MAX_PHOTO_PEOPLE,
    PersonOption,
    add_person,
    create_person_for_photo,
    is_adult_birth_year,
    normalize_person_team,
    people_limit_reached,
    person_creation_policy,
    person_options,
    remove_person,
    resolve_person,
)
from apps.photos.services import can_remove_person
from tests.factories import (
    ModeratorFactory,
    PersonFactory,
    PersonNameFactory,
    PhotoFactory,
    PhotoPersonFactory,
    TeamFactory,
    TeamMembershipFactory,
    UserFactory,
)

pytestmark = pytest.mark.django_db


def test_hidden_person_is_not_found():
    """Скрытое имя не показывается и не находится."""
    PersonFactory(
        first_name="Скрытый",
        last_name="Человек",
        name_visibility=NameVisibility.HIDDEN,
        status=Status.PUBLISHED,
    )
    photo = PhotoFactory()

    assert person_options(photo, None, "Скрытый") == []
    assert resolve_person(photo, None, "Скрытый Человек") == []


def test_first_name_only_found_by_first_name_not_by_last_name():
    """Фамилия при `first_name_only` в поиске не участвует."""
    PersonFactory(
        first_name="Алексей",
        last_name="Петров",
        name_visibility=NameVisibility.FIRST_NAME_ONLY,
        status=Status.PUBLISHED,
    )
    photo = PhotoFactory()

    assert [option.person.first_name for option in person_options(photo, None, "Алекс")]
    assert person_options(photo, None, "Петров") == []
    assert resolve_person(photo, None, "Петров Алексей") == []


def test_foreign_draft_is_hidden_own_draft_is_visible():
    """Чужой черновик в кандидатах не появляется, свой — да."""
    author = UserFactory()
    PersonFactory(
        first_name="Чужой",
        last_name="Черновик",
        created_by=UserFactory(),
        status=Status.DRAFT,
    )
    PersonFactory(
        first_name="Свой",
        last_name="Черновик",
        created_by=author,
        status=Status.DRAFT,
    )
    photo = PhotoFactory(uploaded_by=author)

    labels = [option.label for option in person_options(photo, author, "Черновик")]

    assert any("Свой" in label for label in labels)
    assert not any("Чужой" in label for label in labels)


def test_team_roster_goes_first():
    """Состав команды фото идёт раньше остальных людей."""
    team = TeamFactory()
    photo = PhotoFactory(team=team, year=1994)
    other = PersonFactory(
        first_name="Борис", last_name="Абрамов", status=Status.PUBLISHED
    )
    member = PersonFactory(first_name="Яков", last_name="Яшин", status=Status.PUBLISHED)
    TeamMembershipFactory(team=team, person=member, year_from=1992, year_to=1996)

    options = person_options(photo, None)

    assert [option.person for option in options] == [member, other]
    assert options[0].is_team_member is True
    assert options[1].is_team_member is False


def test_label_has_year_and_team():
    """Подпись несёт год и команду: без них имя не узнать."""
    team = TeamFactory(name="Русстар")
    photo = PhotoFactory(team=team)
    person = PersonFactory(
        first_name="Сергей",
        last_name="Иванов",
        birth_year=1971,
        status=Status.PUBLISHED,
    )
    TeamMembershipFactory(team=team, person=person, year_from=1990, year_to=1995)

    options = person_options(photo, None)

    assert options[0].label == "Сергей Иванов, 1971, Русстар"


def test_extra_team_roster_goes_first():
    """Состав второй команды фото идёт раньше остальных людей."""
    primary = TeamFactory(name="Русстар")
    extra = TeamFactory(name="Соколы")
    photo = PhotoFactory(team=primary, year=1994)
    PhotoTeam.objects.create(photo=photo, team=extra)
    other = PersonFactory(
        first_name="Борис", last_name="Абрамов", status=Status.PUBLISHED
    )
    member = PersonFactory(first_name="Яков", last_name="Яшин", status=Status.PUBLISHED)
    TeamMembershipFactory(team=extra, person=member, year_from=1992, year_to=1996)

    options = person_options(photo, None)

    assert [option.person for option in options] == [member, other]
    assert options[0].is_team_member is True
    assert options[1].is_team_member is False


def test_extra_team_roster_respects_year():
    """Членство второй команды вне года снимка не делает человека своим."""
    primary = TeamFactory(name="Русстар")
    extra = TeamFactory(name="Соколы")
    photo = PhotoFactory(team=primary, year=1994)
    PhotoTeam.objects.create(photo=photo, team=extra)
    member = PersonFactory(
        first_name="Борис", last_name="Абрамов", status=Status.PUBLISHED
    )
    TeamMembershipFactory(team=extra, person=member, year_from=1998, year_to=2000)

    options = person_options(photo, None)

    assert options[0].person == member
    assert options[0].is_team_member is False


def test_label_names_extra_team():
    """Подпись называет команду, в которой человек стоит на снимке."""
    primary = TeamFactory(name="Русстар")
    extra = TeamFactory(name="Соколы")
    photo = PhotoFactory(team=primary, year=1994)
    PhotoTeam.objects.create(photo=photo, team=extra)
    person = PersonFactory(
        first_name="Сергей", last_name="Иванов", status=Status.PUBLISHED
    )
    TeamMembershipFactory(team=extra, person=person, year_from=1990, year_to=1995)

    options = person_options(photo, None)

    assert options[0].label == "Сергей Иванов, 1995, Соколы"
    assert resolve_person(photo, None, "Иванов Сергей") == options


def test_merged_person_is_not_a_candidate():
    """Слитый человек уходит из кандидатов и не находится по имени."""
    target = PersonFactory(
        first_name="Канон", last_name="Иванов", status=Status.PUBLISHED
    )
    duplicate = PersonFactory(
        first_name="Дубль", last_name="Иванов", status=Status.PUBLISHED
    )
    duplicate.merge_into(target)
    photo = PhotoFactory()

    labels = [option.label for option in person_options(photo, None, "Иванов")]

    assert not any("Дубль" in label for label in labels)
    assert resolve_person(photo, None, "Иванов Дубль") == []


def test_reverse_order_finds_person():
    """«Фамилия имя» и «имя фамилия» находят одного и того же человека."""
    person = PersonFactory(
        first_name="Сергей", last_name="Иванов", status=Status.PUBLISHED
    )
    photo = PhotoFactory()

    straight = resolve_person(photo, None, "Сергей Иванов")
    reverse = resolve_person(photo, None, "Иванов Сергей")

    assert [option.person for option in straight] == [person]
    assert [option.person for option in reverse] == [person]


def test_name_variant_finds_person():
    """Вариант имени находит человека, если имя полное."""
    person = PersonFactory(
        first_name="Алексей", last_name="Петров", status=Status.PUBLISHED
    )
    PersonNameFactory(person=person, value="Алеша Петров")
    photo = PhotoFactory()

    found = resolve_person(photo, None, "Алеша Петров")

    assert [option.person for option in found] == [person]


def test_suggestion_candidate_resolves():
    """Кандидат из подсказки находится и резолвом."""
    PersonFactory(first_name="Сергей", last_name="Иванов", status=Status.PUBLISHED)
    photo = PhotoFactory()

    option = person_options(photo, None, "Иванов")[0]

    assert resolve_person(photo, None, option.person.full_name) == [option]


def test_options_are_person_option():
    """Кандидат несёт готовую подпись, а не модель."""
    PersonFactory(first_name="Сергей", last_name="Иванов", status=Status.PUBLISHED)
    photo = PhotoFactory()

    assert isinstance(person_options(photo, None)[0], PersonOption)


def test_limit_counts_links():
    """Предел считается по отметкам фото."""
    photo = PhotoFactory()
    for _ in range(MAX_PHOTO_PEOPLE):
        PhotoPersonFactory(photo=photo)

    assert people_limit_reached(photo) is True


def test_limit_not_reached_for_few_people():
    """Несколько отметок предела не дают."""
    photo = PhotoFactory()
    PhotoPersonFactory(photo=photo)

    assert people_limit_reached(photo) is False


def test_add_person_creates_link_with_author_and_role():
    """Отметка помнит, кто её поставил, и несёт роль."""
    author = UserFactory()
    photo = PhotoFactory(uploaded_by=author)
    person = PersonFactory(status=Status.PUBLISHED)

    link = add_person(
        photo,
        person,
        user=author,
        role=PhotoPersonRole.COACH,
        position="слева второй",
    )

    assert link is not None
    assert link.added_by == author
    assert link.role == PhotoPersonRole.COACH
    assert link.position == "слева второй"


def test_add_person_twice_returns_none():
    """Двойной клик по «Добавить» не падает и не даёт вторую связь."""
    author = UserFactory()
    photo = PhotoFactory(uploaded_by=author)
    person = PersonFactory(status=Status.PUBLISHED)

    assert add_person(photo, person, user=author, role=PhotoPersonRole.PLAYER)
    assert add_person(photo, person, user=author, role=PhotoPersonRole.PLAYER) is None
    assert PhotoPerson.objects.filter(photo=photo, person=person).count() == 1


def test_normalize_person_team_keeps_none():
    """Пустая команда значит основную и остаётся пустой."""
    photo = PhotoFactory(team=TeamFactory())

    assert normalize_person_team(photo, None) is None


def test_normalize_person_team_turns_primary_into_none():
    """Основная команда снимка хранится как `NULL`."""
    primary = TeamFactory()
    photo = PhotoFactory(team=primary)

    assert normalize_person_team(photo, primary) is None


def test_normalize_person_team_keeps_extra_team():
    """Дополнительная команда снимка сохраняется явно."""
    photo = PhotoFactory(team=TeamFactory())
    extra = TeamFactory()
    PhotoTeam.objects.create(photo=photo, team=extra)

    assert normalize_person_team(photo, extra) == extra


def test_normalize_person_team_rejects_foreign_team():
    """Команда, которой нет на снимке, — ошибка, а не запись."""
    photo = PhotoFactory(team=TeamFactory())

    with pytest.raises(ValueError):
        normalize_person_team(photo, TeamFactory())


def test_add_person_saves_extra_team():
    """Отметка помнит дополнительную команду снимка."""
    author = UserFactory()
    photo = PhotoFactory(uploaded_by=author, team=TeamFactory())
    extra = TeamFactory()
    PhotoTeam.objects.create(photo=photo, team=extra)
    person = PersonFactory(status=Status.PUBLISHED)

    link = add_person(
        photo, person, user=author, role=PhotoPersonRole.PLAYER, team=extra
    )

    assert link is not None
    assert link.team == extra
    assert link.effective_team == extra


def test_add_person_turns_primary_team_into_none():
    """Основная команда снимка в отметке остаётся пустой."""
    author = UserFactory()
    primary = TeamFactory()
    photo = PhotoFactory(uploaded_by=author, team=primary)
    person = PersonFactory(status=Status.PUBLISHED)

    link = add_person(
        photo, person, user=author, role=PhotoPersonRole.PLAYER, team=primary
    )

    assert link is not None
    assert link.team is None
    assert link.effective_team == primary


def test_add_person_twice_keeps_existing_team():
    """Повторная отметка не перетирает уже выбранную команду."""
    author = UserFactory()
    photo = PhotoFactory(uploaded_by=author, team=TeamFactory())
    extra = TeamFactory()
    PhotoTeam.objects.create(photo=photo, team=extra)
    person = PersonFactory(status=Status.PUBLISHED)
    link = add_person(
        photo, person, user=author, role=PhotoPersonRole.PLAYER, team=extra
    )

    again = add_person(
        photo, person, user=author, role=PhotoPersonRole.PLAYER, team=None
    )

    assert again is None
    link.refresh_from_db()
    assert link.team == extra


def test_add_person_refuses_at_limit():
    """Предел людей на фото отказывает в новой отметке."""
    author = UserFactory()
    photo = PhotoFactory(uploaded_by=author)
    for _ in range(MAX_PHOTO_PEOPLE):
        PhotoPersonFactory(photo=photo)
    person = PersonFactory(status=Status.PUBLISHED)

    assert add_person(photo, person, user=author, role=PhotoPersonRole.PLAYER) is None


def test_remove_person_deletes_link():
    """Снятие отметки убирает связь."""
    photo = PhotoFactory()
    link = PhotoPersonFactory(photo=photo)

    assert remove_person(photo, link) is True
    assert not PhotoPerson.objects.filter(pk=link.pk).exists()


def test_remove_person_of_another_photo_does_nothing():
    """Связь чужого фото по угаданному номеру не снимается."""
    photo = PhotoFactory()
    other_link = PhotoPersonFactory()

    assert remove_person(photo, other_link) is False
    assert PhotoPerson.objects.filter(pk=other_link.pk).exists()


def test_remove_missing_link_returns_false():
    """Повторное снятие отвечает «отметки уже нет»."""
    photo = PhotoFactory()
    link = PhotoPersonFactory(photo=photo)
    remove_person(photo, link)

    assert remove_person(photo, link) is False


def test_create_person_is_draft_for_regular_author():
    """Обычный автор заводит черновик: публикует модератор."""
    author = UserFactory()
    photo = PhotoFactory(uploaded_by=author)
    person = Person(first_name="Сергей", last_name="Иванов")

    created = create_person_for_photo(
        photo, person, user=author, role=PhotoPersonRole.PLAYER
    )

    assert created.pk is not None
    assert created.status == Status.DRAFT
    assert created.created_by == author
    assert PhotoPerson.objects.filter(photo=photo, person=created).exists()


def test_create_person_for_photo_passes_team_to_link():
    """Команда отметки доходит до созданного человека."""
    author = UserFactory()
    photo = PhotoFactory(uploaded_by=author, team=TeamFactory())
    extra = TeamFactory()
    PhotoTeam.objects.create(photo=photo, team=extra)
    person = Person(first_name="Сергей", last_name="Иванов")

    created = create_person_for_photo(
        photo, person, user=author, role=PhotoPersonRole.PLAYER, team=extra
    )

    link = PhotoPerson.objects.get(photo=photo, person=created)
    assert link.team == extra


def test_create_person_is_published_for_trusted_author():
    """Доверенный автор публикует человека сразу."""
    author = UserFactory(is_trusted=True)
    photo = PhotoFactory(uploaded_by=author)
    person = Person(first_name="Сергей", last_name="Иванов")

    created = create_person_for_photo(
        photo, person, user=author, role=PhotoPersonRole.PLAYER
    )

    assert created.status == Status.PUBLISHED
    assert created.moderated_by is None


def test_create_person_by_contributor_is_draft_with_first_name_only():
    """Вкладчик на чужом опубликованном фото не публикует фамилию.

    `full`, переданный подделанным POST, политика перезаписывает:
    фамилию несовершеннолетнего публикует модератор (инвариант № 8).
    """
    photo = PhotoFactory(status=Status.PUBLISHED)
    person = Person(
        first_name="Сергей",
        last_name="Иванов",
        name_visibility=NameVisibility.FULL,
    )

    created = create_person_for_photo(
        photo,
        person,
        user=UserFactory(),
        role=PhotoPersonRole.PLAYER,
    )

    assert created.status == Status.DRAFT
    assert created.name_visibility == NameVisibility.FIRST_NAME_ONLY


def test_create_person_by_contributor_with_adult_year_opens_full_name():
    """Год рождения доказывает совершеннолетие — фамилия открыта.

    Статус остаётся черновиком (решение владельца, вариант A): модератор
    публикует одним кликом, но опечатка не уходит в архив сразу.
    """
    photo = PhotoFactory(status=Status.PUBLISHED)
    person = Person(
        first_name="Сергей",
        last_name="Иванов",
        birth_year=1975,
        name_visibility=NameVisibility.FIRST_NAME_ONLY,
    )

    created = create_person_for_photo(
        photo,
        person,
        user=UserFactory(),
        role=PhotoPersonRole.PLAYER,
    )

    assert created.status == Status.DRAFT
    assert created.name_visibility == NameVisibility.FULL
    assert created.birth_year == 1975


def test_create_person_by_contributor_with_minor_year_stays_first_name_only():
    """Молодой год и подделанный `full` фамилию не открывают."""
    photo = PhotoFactory(status=Status.PUBLISHED)
    person = Person(
        first_name="Сергей",
        last_name="Иванов",
        birth_year=date.today().year - 10,
        name_visibility=NameVisibility.FULL,
    )

    created = create_person_for_photo(
        photo,
        person,
        user=UserFactory(),
        role=PhotoPersonRole.PLAYER,
    )

    assert created.name_visibility == NameVisibility.FIRST_NAME_ONLY


def test_create_person_by_author_keeps_chosen_visibility():
    """Автор выбирает видимость сам, политика её не трогает."""
    author = UserFactory()
    photo = PhotoFactory(uploaded_by=author)
    person = Person(
        first_name="Сергей",
        last_name="Иванов",
        name_visibility=NameVisibility.FIRST_NAME_ONLY,
    )

    created = create_person_for_photo(
        photo, person, user=author, role=PhotoPersonRole.PLAYER
    )

    assert created.status == Status.DRAFT
    assert created.name_visibility == NameVisibility.FIRST_NAME_ONLY


def test_create_person_by_trusted_keeps_chosen_visibility():
    """Доверенный публикует сразу и сохраняет свой выбор видимости."""
    author = UserFactory(is_trusted=True)
    photo = PhotoFactory(status=Status.PUBLISHED)
    person = Person(
        first_name="Сергей",
        last_name="Иванов",
        name_visibility=NameVisibility.FULL,
    )

    created = create_person_for_photo(
        photo, person, user=author, role=PhotoPersonRole.PLAYER
    )

    assert created.status == Status.PUBLISHED
    assert created.name_visibility == NameVisibility.FULL


def test_create_person_writes_alias_as_name_variant():
    """Введённое в альбоме написание иначе не найдётся поиском."""
    author = UserFactory()
    photo = PhotoFactory(uploaded_by=author)
    person = Person(first_name="Алексей", last_name="Петров")

    created = create_person_for_photo(
        photo,
        person,
        user=author,
        role=PhotoPersonRole.PLAYER,
        alias="Алеша Петров",
    )

    variant = PersonName.objects.get(person=created, value="Алеша Петров")
    assert variant.kind == NameKind.ALT_SPELLING


def test_create_person_skips_alias_equal_to_full_name():
    """Вариант, совпадающий с полным именем, — мусор для слияния."""
    author = UserFactory()
    photo = PhotoFactory(uploaded_by=author)
    person = Person(first_name="Сергей", last_name="Иванов")

    created = create_person_for_photo(
        photo,
        person,
        user=author,
        role=PhotoPersonRole.PLAYER,
        alias="Сергей Иванов",
    )

    assert not PersonName.objects.filter(person=created).exists()


def test_create_person_rolls_back_when_link_fails(monkeypatch):
    """Человек без отметки при ошибке не остаётся сиротой в архиве."""
    author = UserFactory()
    photo = PhotoFactory(uploaded_by=author)
    person = Person(first_name="Сергей", last_name="Иванов")

    def broken(*args, **kwargs):
        raise RuntimeError("storage down")

    monkeypatch.setattr("apps.photos.people.add_person", broken)

    with pytest.raises(RuntimeError):
        create_person_for_photo(photo, person, user=author, role=PhotoPersonRole.PLAYER)

    assert not Person.objects.filter(first_name="Сергей", last_name="Иванов").exists()


def test_create_person_refuses_at_limit_without_saving_person():
    """При пределе человек не заводится: сирота в архиве хуже отказа."""
    author = UserFactory()
    photo = PhotoFactory(uploaded_by=author)
    for _ in range(MAX_PHOTO_PEOPLE):
        PhotoPersonFactory(photo=photo)
    person = Person(first_name="Сергей", last_name="Иванов")

    with pytest.raises(ValueError):
        create_person_for_photo(photo, person, user=author, role=PhotoPersonRole.PLAYER)

    assert not Person.objects.filter(first_name="Сергей", last_name="Иванов").exists()


class TestCanRemovePerson:
    """Снятие — отдельное право, а не `can_edit_photo`.

    Доверенный снимает ошибочную отметку на опубликованном фото, но
    не получает полную правку чужих метаданных.
    """

    def test_anonymous_cannot_remove(self, baseball):
        photo = PhotoFactory(sport=baseball)

        assert can_remove_person(None, photo) is False

    def test_author_can_remove(self, user, baseball):
        photo = PhotoFactory(uploaded_by=user, sport=baseball)

        assert can_remove_person(user, photo) is True

    def test_moderator_of_same_sport_can_remove(self, baseball):
        photo = PhotoFactory(sport=baseball)

        assert (
            can_remove_person(ModeratorFactory(moderated_sports=[baseball]), photo)
            is True
        )

    def test_moderator_of_another_sport_cannot_remove(self, baseball, softball):
        photo = PhotoFactory(sport=softball)

        moderator = ModeratorFactory(moderated_sports=[baseball])
        assert can_remove_person(moderator, photo) is False

    def test_trusted_can_remove_on_published_photo(self, baseball):
        photo = PhotoFactory(sport=baseball, status=Status.PUBLISHED)

        assert can_remove_person(UserFactory(is_trusted=True), photo) is True

    def test_trusted_cannot_remove_on_foreign_draft(self, baseball):
        photo = PhotoFactory(sport=baseball, status=Status.DRAFT)

        assert can_remove_person(UserFactory(is_trusted=True), photo) is False

    def test_regular_user_cannot_remove(self, baseball):
        photo = PhotoFactory(sport=baseball, status=Status.PUBLISHED)

        assert can_remove_person(UserFactory(), photo) is False


class TestIsAdultBirthYear:
    """Совершеннолетие по году: запас в год, потому что даты нет."""

    def test_born_2007_is_adult_in_2026(self):
        assert is_adult_birth_year(2007, today=date(2026, 12, 5)) is True

    def test_born_2008_is_not_adult_in_2026(self):
        """Восемнадцать может ещё не исполниться — фамилия закрыта."""
        assert is_adult_birth_year(2008, today=date(2026, 12, 5)) is False

    def test_empty_year_is_not_adult(self):
        assert is_adult_birth_year(None, today=date(2026, 12, 5)) is False

    def test_future_year_is_not_adult(self):
        assert is_adult_birth_year(2030, today=date(2026, 12, 5)) is False

    def test_margin_moves_with_today(self):
        """Порог считается от текущего года, а не от зашитой даты."""
        assert is_adult_birth_year(2008, today=date(2027, 1, 1)) is True
        assert is_adult_birth_year(2009, today=date(2027, 1, 1)) is False


class TestPersonCreationPolicy:
    """Правило создания: статус и видимость имени.

    Обычный вошедший не выбирает видимость: фамилию публикует модератор.
    """

    def test_regular_user_gets_draft_first_name_only(self, baseball):
        photo = PhotoFactory(sport=baseball, status=Status.PUBLISHED)

        policy = person_creation_policy(UserFactory(), photo)

        assert policy.status == Status.DRAFT
        assert policy.name_visibility == NameVisibility.FIRST_NAME_ONLY
        assert policy.can_choose_visibility is False

    def test_regular_user_with_adult_year_gets_full_name(self, baseball):
        """Год доказывает совершеннолетие — фамилию можно открыть сразу."""
        photo = PhotoFactory(sport=baseball, status=Status.PUBLISHED)

        policy = person_creation_policy(UserFactory(), photo, birth_year=1975)

        assert policy.status == Status.DRAFT
        assert policy.name_visibility == NameVisibility.FULL
        assert policy.can_choose_visibility is False

    def test_regular_user_with_minor_year_gets_first_name_only(self, baseball):
        photo = PhotoFactory(sport=baseball, status=Status.PUBLISHED)

        policy = person_creation_policy(
            UserFactory(), photo, birth_year=date.today().year - 10
        )

        assert policy.name_visibility == NameVisibility.FIRST_NAME_ONLY

    def test_author_choice_does_not_depend_on_birth_year(self, user, baseball):
        """У привилегированного видимость из формы, год её не меняет."""
        photo = PhotoFactory(uploaded_by=user, sport=baseball)

        policy = person_creation_policy(user, photo, birth_year=1975)

        assert policy.name_visibility is None
        assert policy.can_choose_visibility is True

    def test_anonymous_gets_draft_first_name_only(self, baseball):
        photo = PhotoFactory(sport=baseball, status=Status.PUBLISHED)

        policy = person_creation_policy(None, photo)

        assert policy.status == Status.DRAFT
        assert policy.can_choose_visibility is False

    def test_author_gets_draft_and_choice(self, user, baseball):
        photo = PhotoFactory(uploaded_by=user, sport=baseball)

        policy = person_creation_policy(user, photo)

        assert policy.status == Status.DRAFT
        assert policy.name_visibility is None
        assert policy.can_choose_visibility is True

    def test_moderator_gets_draft_and_choice(self, baseball):
        photo = PhotoFactory(sport=baseball)

        policy = person_creation_policy(
            ModeratorFactory(moderated_sports=[baseball]), photo
        )

        assert policy.status == Status.DRAFT
        assert policy.can_choose_visibility is True

    def test_trusted_gets_published_and_choice(self, baseball):
        photo = PhotoFactory(sport=baseball, status=Status.PUBLISHED)

        policy = person_creation_policy(UserFactory(is_trusted=True), photo)

        assert policy.status == Status.PUBLISHED
        assert policy.can_choose_visibility is True


def _form(photo, user, data):
    return PhotoPersonForm(data=data, photo=photo, user=user)


def test_form_resolves_single_person():
    """Одно совпадение попадает в `cleaned_data` готовым объектом."""
    person = PersonFactory(
        first_name="Сергей", last_name="Иванов", status=Status.PUBLISHED
    )
    photo = PhotoFactory()

    form = _form(photo, None, {"person_name": "Иванов Сергей", "role": "player"})

    assert form.is_valid()
    assert form.cleaned_data["person"] == person


def test_form_reports_unknown_name():
    """Ненайденное имя даёт ошибку и текст для ссылки «Завести нового»."""
    photo = PhotoFactory()

    form = _form(photo, None, {"person_name": "Неизвестный Никто", "role": "player"})

    assert not form.is_valid()
    assert form.unresolved == "Неизвестный Никто"
    assert "person_name" in form.errors


def test_form_reports_two_namesakes():
    """Два тёзки не угадываются: форма просит уточнить."""
    PersonFactory(first_name="Сергей", last_name="Иванов", status=Status.PUBLISHED)
    PersonFactory(first_name="Сергей", last_name="Иванов", status=Status.PUBLISHED)
    photo = PhotoFactory()

    form = _form(photo, None, {"person_name": "Иванов Сергей", "role": "player"})

    assert not form.is_valid()
    assert len(form.ambiguous) == 2
    assert form.unresolved == ""


def test_form_suggestions_are_candidates():
    """Подсказки берутся из той же выборки, что и резолв."""
    PersonFactory(first_name="Сергей", last_name="Иванов", status=Status.PUBLISHED)
    photo = PhotoFactory()

    form = _form(photo, None, {})

    assert [option.person.last_name for option in form.suggestions] == ["Иванов"]


def test_create_form_requires_confirm_for_namesake():
    """Однофамильца без подтверждения не заводим."""
    PersonFactory(first_name="Сергей", last_name="Иванов", status=Status.PUBLISHED)
    photo = PhotoFactory()

    form = _create_form(
        photo,
        None,
        {
            "first_name": "Сергей",
            "last_name": "Иванов",
            "name_visibility": NameVisibility.FULL,
            "role": "player",
        },
    )

    assert not form.is_valid()
    assert form.duplicates
    assert "first_name" in form.errors


def test_create_form_accepts_confirmed_namesake():
    """С подтверждением форма валидна и отдаёт несохранённого человека."""
    PersonFactory(first_name="Сергей", last_name="Иванов", status=Status.PUBLISHED)
    photo = PhotoFactory()

    form = _create_form(
        photo,
        None,
        {
            "first_name": "Сергей",
            "last_name": "Иванов",
            "name_visibility": NameVisibility.FIRST_NAME_ONLY,
            "role": "player",
            "confirm_duplicate": "on",
        },
    )

    assert form.is_valid()
    person = form.save(commit=False)
    assert person.pk is None
    assert person.name_visibility == NameVisibility.FIRST_NAME_ONLY


def _create_form(photo, user, data):
    return PersonCreateForm(data=data, photo=photo, user=user)


def test_create_form_hides_visibility_from_regular_user():
    """Обычный вкладчик не видит поле: фамилию публикует модератор."""
    photo = PhotoFactory(status=Status.PUBLISHED)

    form = PersonCreateForm(photo=photo, user=UserFactory())

    assert "name_visibility" not in form.fields
    assert form.policy.can_choose_visibility is False


def test_create_form_is_valid_without_visibility_for_regular_user():
    """Поле убрано — форма обязана быть валидной без него."""
    photo = PhotoFactory(status=Status.PUBLISHED)

    form = _create_form(
        photo,
        UserFactory(),
        {"first_name": "Пётр", "last_name": "Сидоров", "role": "player"},
    )

    assert form.is_valid()


def test_create_form_forces_first_name_only_for_regular_user():
    """`full` из подделанного POST не проходит: инвариант № 8."""
    photo = PhotoFactory(status=Status.PUBLISHED)

    form = _create_form(
        photo,
        UserFactory(),
        {
            "first_name": "Пётр",
            "last_name": "Сидоров",
            "name_visibility": NameVisibility.FULL,
            "role": "player",
        },
    )

    assert form.is_valid()
    person = form.save(commit=False)
    assert person.name_visibility == NameVisibility.FIRST_NAME_ONLY


def test_create_form_birth_year_is_optional():
    """Год рождения не обязателен: у ветеранов его часто не помнят."""
    photo = PhotoFactory(status=Status.PUBLISHED)

    form = _create_form(
        photo,
        UserFactory(),
        {"first_name": "Пётр", "last_name": "Сидоров", "role": "player"},
    )

    assert "birth_year" in form.fields
    assert form.fields["birth_year"].required is False
    assert form.is_valid()


def test_create_form_saves_birth_year():
    """Год доходит до несохранённого человека вместе с остальными полями."""
    photo = PhotoFactory(status=Status.PUBLISHED)

    form = _create_form(
        photo,
        UserFactory(),
        {
            "first_name": "Пётр",
            "last_name": "Сидоров",
            "birth_year": "1975",
            "role": "player",
        },
    )

    assert form.is_valid()
    assert form.save(commit=False).birth_year == 1975


def test_create_form_opens_full_name_for_adult_year():
    """Год доказывает совершеннолетие — фамилия открывается."""
    photo = PhotoFactory(status=Status.PUBLISHED)

    form = _create_form(
        photo,
        UserFactory(),
        {
            "first_name": "Пётр",
            "last_name": "Сидоров",
            "birth_year": "1975",
            "name_visibility": NameVisibility.FIRST_NAME_ONLY,
            "role": "player",
        },
    )

    assert form.is_valid()
    assert form.save(commit=False).name_visibility == NameVisibility.FULL


def test_create_form_rejects_future_birth_year():
    """Будущий год — опечатка, а не утверждение о человеке."""
    photo = PhotoFactory(status=Status.PUBLISHED)

    form = _create_form(
        photo,
        UserFactory(),
        {
            "first_name": "Пётр",
            "last_name": "Сидоров",
            "birth_year": str(date.today().year + 1),
            "role": "player",
        },
    )

    assert not form.is_valid()
    assert "birth_year" in form.errors


def test_create_form_shows_visibility_to_author():
    """Автор выбирает видимость имени сам."""
    author = UserFactory()
    photo = PhotoFactory(uploaded_by=author)

    form = PersonCreateForm(photo=photo, user=author)

    assert "name_visibility" in form.fields
    assert form.policy.can_choose_visibility is True


def test_create_form_shows_visibility_to_moderator(baseball):
    """Модератор области видит поле: он и решает судьбу фамилии."""
    photo = PhotoFactory(sport=baseball)

    form = PersonCreateForm(
        photo=photo, user=ModeratorFactory(moderated_sports=[baseball])
    )

    assert "name_visibility" in form.fields


def test_create_form_keeps_author_visibility_choice():
    """Выбор автора доходит до несохранённого человека."""
    author = UserFactory()
    photo = PhotoFactory(uploaded_by=author)

    form = _create_form(
        photo,
        author,
        {
            "first_name": "Пётр",
            "last_name": "Сидоров",
            "name_visibility": NameVisibility.FULL,
            "role": "player",
        },
    )

    assert form.is_valid()
    assert form.save(commit=False).name_visibility == NameVisibility.FULL


def test_confirmed_form_saves_person_with_link():
    """Подтверждённая форма сохраняется вместе с отметкой через сервис."""
    author = UserFactory()
    photo = PhotoFactory(uploaded_by=author)
    PersonFactory(first_name="Сергей", last_name="Иванов", status=Status.PUBLISHED)

    form = _create_form(
        photo,
        author,
        {
            "first_name": "Сергей",
            "last_name": "Иванов",
            "name_visibility": NameVisibility.FIRST_NAME_ONLY,
            "role": "coach",
            "alias": "Сережа Иванов",
            "confirm_duplicate": "on",
        },
    )
    assert form.is_valid()

    created = create_person_for_photo(
        photo,
        form.save(commit=False),
        user=author,
        role=form.cleaned_data["role"],
        position=form.cleaned_data["position"],
        alias=form.cleaned_data["alias"],
    )

    assert created.pk is not None
    assert PersonName.objects.filter(person=created, value="Сережа Иванов").exists()
    link = PhotoPerson.objects.get(photo=photo, person=created)
    assert link.role == PhotoPersonRole.COACH
    assert link.added_by == author


EDIT_URL = "/photos/{pk}/edit/"
ADD_URL = "/photos/{pk}/people/add/"
NEW_URL = "/photos/{pk}/people/new/"
REMOVE_URL = "/photos/{pk}/people/{link}/remove/"
LOGIN_URL = "/accounts/login/"


def _url(template, photo, link=None):
    return template.format(pk=photo.pk, link=getattr(link, "pk", None))


def _published_person(**kwargs):
    return PersonFactory(status=Status.PUBLISHED, **kwargs)


class TestPhotoPersonAdd:
    """Добавление отметки с правки фото: доступ и ответы формы."""

    def test_anonymous_post_goes_to_login_with_edit_next(self, client, baseball):
        photo = PhotoFactory(sport=baseball)
        edit_url = _url(EDIT_URL, photo)

        response = client.post(
            _url(ADD_URL, photo),
            {"person_name": "Иванов Сергей", "role": "player", "next": edit_url},
        )

        assert response.status_code == 302
        assert response["Location"] == f"{LOGIN_URL}?next={edit_url}"

    def test_get_is_not_allowed(self, client, user, baseball):
        """Отметка — действие, а не страница: GET отвечает 405."""
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        client.force_login(user)

        assert client.get(_url(ADD_URL, photo)).status_code == 405

    def test_author_adds_person(self, client, user, baseball):
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        person = _published_person(first_name="Сергей", last_name="Иванов")
        client.force_login(user)

        response = client.post(
            _url(ADD_URL, photo),
            {
                "person_name": "Иванов Сергей",
                "role": "coach",
                "position": "слева второй",
                "next": _url(EDIT_URL, photo),
            },
        )

        assert response.status_code == 302
        assert response["Location"] == _url(EDIT_URL, photo)
        link = PhotoPerson.objects.get(photo=photo, person=person)
        assert link.role == PhotoPersonRole.COACH
        assert link.added_by == user

    def test_author_adds_person_with_extra_team(self, client, user, baseball):
        """Команда отметки с формы добавления сохраняется явным значением."""
        primary = TeamFactory(sport=baseball)
        photo = PhotoFactory(uploaded_by=user, sport=baseball, team=primary)
        extra = TeamFactory(sport=baseball, name="Грин Сокс")
        PhotoTeam.objects.create(photo=photo, team=extra)
        person = _published_person(first_name="Сергей", last_name="Иванов")
        client.force_login(user)

        response = client.post(
            _url(ADD_URL, photo),
            {
                "person_name": "Иванов Сергей",
                "role": "player",
                "team": extra.pk,
                "next": _url(EDIT_URL, photo),
            },
        )

        assert response.status_code == 302
        link = PhotoPerson.objects.get(photo=photo, person=person)
        assert link.team == extra

    def test_author_sees_success_message(self, client, user, baseball):
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        _published_person(first_name="Сергей", last_name="Иванов")
        client.force_login(user)

        response = client.post(
            _url(ADD_URL, photo),
            {"person_name": "Иванов Сергей", "role": "player"},
            follow=True,
        )

        assert "Человек отмечен на фото" in response.content.decode()

    def test_repeated_add_says_already_marked(self, client, user, baseball):
        """Двойной клик не даёт вторую связь и не молчит."""
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        person = _published_person(first_name="Сергей", last_name="Иванов")
        PhotoPersonFactory(photo=photo, person=person)
        client.force_login(user)

        response = client.post(
            _url(ADD_URL, photo),
            {"person_name": "Иванов Сергей", "role": "player"},
            follow=True,
        )

        assert "уже отмечен" in response.content.decode()
        assert PhotoPerson.objects.filter(photo=photo, person=person).count() == 1

    def test_unknown_name_returns_page_with_field_error(self, client, user, baseball):
        """Невалидный POST отвечает 400: человек видит, что не так с именем."""
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        client.force_login(user)

        response = client.post(
            _url(ADD_URL, photo),
            {"person_name": "Неизвестный Никто", "role": "player"},
        )

        assert response.status_code == 400
        assert "person_name" in response.context["people_form"].errors
        assert PhotoPerson.objects.filter(photo=photo).count() == 0

    def test_contributor_adds_person_to_foreign_published_photo(
        self, client, user, other_user, baseball
    ):
        """Отметить существующего может любой вошедший: знание не у автора."""
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        person = _published_person(first_name="Сергей", last_name="Иванов")
        client.force_login(other_user)

        response = client.post(
            _url(ADD_URL, photo), {"person_name": "Иванов Сергей", "role": "player"}
        )

        assert response.status_code == 302
        link = PhotoPerson.objects.get(photo=photo, person=person)
        assert link.added_by == other_user

    def test_contributor_returns_to_contribute_page(
        self, client, user, other_user, baseball
    ):
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        _published_person(first_name="Сергей", last_name="Иванов")
        client.force_login(other_user)
        contribute_url = f"/photos/{photo.pk}/contribute/"

        response = client.post(
            _url(ADD_URL, photo),
            {
                "person_name": "Иванов Сергей",
                "role": "player",
                "next": contribute_url,
            },
        )

        assert response.status_code == 302
        assert response["Location"] == contribute_url

    def test_contributor_invalid_name_returns_contribute_page(
        self, client, user, other_user, baseball
    ):
        """Невалидное имя у вкладчика рисует дополнение, а не правку."""
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        client.force_login(other_user)

        response = client.post(
            _url(ADD_URL, photo),
            {
                "person_name": "Неизвестный Никто",
                "role": "player",
                "return_page": "contribute",
            },
        )

        assert response.status_code == 400
        assert response.templates[0].name == "photos/contribute.html"
        assert "person_name" in response.context["people_form"].errors
        assert not PhotoPerson.objects.filter(photo=photo).exists()

    def test_forged_return_page_edit_renders_contribute(
        self, client, user, other_user, baseball
    ):
        """`return_page` — подсказка: право проверяется заново."""
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        client.force_login(other_user)

        response = client.post(
            _url(ADD_URL, photo),
            {
                "person_name": "Неизвестный Никто",
                "role": "player",
                "return_page": "edit",
            },
        )

        assert response.status_code == 400
        assert response.templates[0].name == "photos/contribute.html"

    def test_foreign_draft_gives_404(self, client, user, other_user, baseball):
        photo = PhotoFactory(uploaded_by=user, sport=baseball, status=Status.DRAFT)
        _published_person(first_name="Сергей", last_name="Иванов")
        client.force_login(other_user)

        response = client.post(
            _url(ADD_URL, photo), {"person_name": "Иванов Сергей", "role": "player"}
        )

        assert response.status_code == 404
        assert not PhotoPerson.objects.filter(photo=photo).exists()


class TestPhotoPersonRemove:
    """Снятие отметки: только POST и только своя связь."""

    def test_author_removes_link(self, client, user, baseball):
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        link = PhotoPersonFactory(photo=photo)
        client.force_login(user)

        response = client.post(
            _url(REMOVE_URL, photo, link), {"next": _url(EDIT_URL, photo)}
        )

        assert response.status_code == 302
        assert not PhotoPerson.objects.filter(pk=link.pk).exists()

    def test_remove_message_is_shown(self, client, user, baseball):
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        link = PhotoPersonFactory(photo=photo)
        client.force_login(user)

        response = client.post(_url(REMOVE_URL, photo, link), follow=True)

        assert "Отметка снята" in response.content.decode()

    def test_link_of_another_photo_is_not_removed(self, client, user, baseball):
        """Номер связи угадывается по порядку: чужое фото не трогаем."""
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        foreign_link = PhotoPersonFactory()
        client.force_login(user)

        response = client.post(
            _url(REMOVE_URL, photo, foreign_link),
            {"next": _url(EDIT_URL, photo)},
        )

        assert response.status_code == 302
        assert PhotoPerson.objects.filter(pk=foreign_link.pk).exists()

    def test_get_is_not_allowed(self, client, user, baseball):
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        link = PhotoPersonFactory(photo=photo)
        client.force_login(user)

        assert client.get(_url(REMOVE_URL, photo, link)).status_code == 405

    def test_foreign_photo_gives_404(self, client, user, other_user, baseball):
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        link = PhotoPersonFactory(photo=photo)
        client.force_login(other_user)

        assert client.post(_url(REMOVE_URL, photo, link)).status_code == 404

    def test_trusted_removes_link_on_foreign_published_photo(
        self, client, user, baseball
    ):
        """Доверенный исправляет ошибочную отметку, не получая правки фото."""
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        link = PhotoPersonFactory(photo=photo)
        client.force_login(UserFactory(is_trusted=True))

        response = client.post(_url(REMOVE_URL, photo, link))

        assert response.status_code == 302
        assert not PhotoPerson.objects.filter(pk=link.pk).exists()

    def test_trusted_cannot_remove_on_foreign_draft(self, client, user, baseball):
        photo = PhotoFactory(uploaded_by=user, sport=baseball, status=Status.DRAFT)
        link = PhotoPersonFactory(photo=photo)
        client.force_login(UserFactory(is_trusted=True))

        assert client.post(_url(REMOVE_URL, photo, link)).status_code == 404
        assert PhotoPerson.objects.filter(pk=link.pk).exists()


class TestPhotoPersonCreate:
    """Создание человека из правки: доступ и возврат на правку."""

    def test_anonymous_get_goes_to_login(self, client, baseball):
        photo = PhotoFactory(sport=baseball)
        url = _url(NEW_URL, photo)

        response = client.get(url)

        assert response.status_code == 302
        assert response["Location"] == f"{LOGIN_URL}?next={url}"

    def test_contributor_creates_person_on_foreign_published_photo(
        self, client, user, other_user, baseball
    ):
        """Обычный вкладчик заводит черновик с именем без фамилии."""
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        client.force_login(other_user)

        response = client.post(
            _url(NEW_URL, photo),
            {
                "first_name": "Сергей",
                "last_name": "Иванов",
                "name_visibility": NameVisibility.FULL,
                "role": "player",
            },
        )

        assert response.status_code == 302
        assert response["Location"] == f"/photos/{photo.pk}/"
        person = Person.objects.get(first_name="Сергей", last_name="Иванов")
        assert person.created_by == other_user
        assert person.status == Status.DRAFT
        assert person.name_visibility == NameVisibility.FIRST_NAME_ONLY
        assert PhotoPerson.objects.filter(photo=photo, person=person).exists()

    def test_author_creates_person_with_extra_team(self, client, user, baseball):
        """Новый человек с многокомандного снимка получает команду отметки."""
        primary = TeamFactory(sport=baseball)
        photo = PhotoFactory(uploaded_by=user, sport=baseball, team=primary)
        extra = TeamFactory(sport=baseball, name="Грин Сокс")
        PhotoTeam.objects.create(photo=photo, team=extra)
        client.force_login(user)

        response = client.post(
            _url(NEW_URL, photo),
            {
                "first_name": "Сергей",
                "last_name": "Иванов",
                "name_visibility": NameVisibility.FULL,
                "role": "player",
                "team": extra.pk,
            },
        )

        assert response.status_code == 302
        link = PhotoPerson.objects.get(photo=photo, person__first_name="Сергей")
        assert link.team == extra

    def test_create_page_shows_policy_to_contributor(
        self, client, user, other_user, baseball
    ):
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        client.force_login(other_user)

        response = client.get(_url(NEW_URL, photo))

        assert response.status_code == 200
        assert response.context["policy"].can_choose_visibility is False
        assert response.context["return_url"] == f"/photos/{photo.pk}/"
        html = response.content.decode()
        assert (
            "Фамилия публикуется, только если человек совершеннолетний: "
            "укажите год рождения." in html
        )
        assert f'name="next" value="/photos/{photo.pk}/"' in html
        assert f'href="/photos/{photo.pk}/"' in html
        assert 'name="birth_year"' in html

    def test_foreign_draft_gives_404(self, client, user, other_user, baseball):
        photo = PhotoFactory(uploaded_by=user, sport=baseball, status=Status.DRAFT)
        client.force_login(other_user)

        assert client.get(_url(NEW_URL, photo)).status_code == 404
        assert (
            client.post(_url(NEW_URL, photo), {"first_name": "Сергей"}).status_code
            == 404
        )

    def test_post_creates_person_and_returns_to_edit(self, client, user, baseball):
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        client.force_login(user)

        response = client.post(
            _url(NEW_URL, photo),
            {
                "first_name": "Сергей",
                "last_name": "Иванов",
                "name_visibility": NameVisibility.FULL,
                "role": "player",
                "alias": "Сережа Иванов",
                "next": _url(EDIT_URL, photo),
            },
        )

        assert response.status_code == 302
        assert response["Location"] == _url(EDIT_URL, photo)
        person = Person.objects.get(first_name="Сергей", last_name="Иванов")
        assert person.created_by == user
        assert person.status == Status.DRAFT
        assert PersonName.objects.filter(person=person, value="Сережа Иванов").exists()
        assert PhotoPerson.objects.filter(photo=photo, person=person).exists()

    def test_success_without_next_goes_to_photo(self, client, user, baseball):
        """Без `next` возврат ведёт на страницу фото, а не в кабинет."""
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        client.force_login(user)

        response = client.post(
            _url(NEW_URL, photo),
            {
                "first_name": "Сергей",
                "last_name": "Иванов",
                "name_visibility": NameVisibility.FULL,
                "role": "player",
            },
        )

        assert response.status_code == 302
        assert response["Location"] == f"/photos/{photo.pk}/"

    def test_create_page_shows_claim_button_without_person_card(
        self, client, user, baseball
    ):
        """Пользователь без своей карточки видит кнопку «Это я»."""
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        client.force_login(user)

        html = client.get(_url(NEW_URL, photo)).content.decode()

        assert 'name="claim_self"' in html
        assert "Это я" in html

    def test_create_page_hides_claim_button_with_person_card(
        self, client, user, baseball
    ):
        """У кого уже есть карточка, тому «Это я» не предлагается."""
        person = PersonFactory()
        user.person = person
        user.save(update_fields=["person"])
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        client.force_login(user)

        html = client.get(_url(NEW_URL, photo)).content.decode()

        assert 'name="claim_self"' not in html

    def test_claim_self_post_opens_claim_page(self, client, user, baseball):
        """Кнопка «Это я» заводит человека и открывает заявку."""
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        client.force_login(user)

        response = client.post(
            _url(NEW_URL, photo),
            {
                "first_name": "Сергей",
                "last_name": "Иванов",
                "name_visibility": NameVisibility.FULL,
                "role": "player",
                "claim_self": "1",
            },
        )

        person = Person.objects.get(first_name="Сергей", last_name="Иванов")
        assert response.status_code == 302
        assert response["Location"] == reverse(
            "catalog:person_claim", args=[person.slug]
        )
        assert person.created_by == user
        assert PhotoPerson.objects.filter(photo=photo, person=person).exists()

        page = client.get(response["Location"])
        assert page.status_code == 200
        assert "Карточка ещё не опубликована" in page.content.decode()

    def test_claim_self_is_ignored_when_user_has_person_card(
        self, client, user, baseball
    ):
        """Подделанная кнопка не открывает заявку тому, кому нельзя."""
        person = PersonFactory()
        user.person = person
        user.save(update_fields=["person"])
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        client.force_login(user)

        response = client.post(
            _url(NEW_URL, photo),
            {
                "first_name": "Сергей",
                "last_name": "Иванов",
                "name_visibility": NameVisibility.FULL,
                "role": "player",
                "claim_self": "1",
            },
        )

        assert response.status_code == 302
        assert response["Location"] == f"/photos/{photo.pk}/"
        assert Person.objects.filter(first_name="Сергей").exists()


class TestPhotoPeoplePage:
    """Блок «Люди на фото» на странице правки и страница создания."""

    def test_edit_page_lists_marked_people(self, client, user, baseball):
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        person = _published_person(first_name="Сергей", last_name="Иванов")
        PhotoPersonFactory(
            photo=photo, person=person, role=PhotoPersonRole.COACH, position="слева"
        )
        client.force_login(user)

        html = client.get(_url(EDIT_URL, photo)).content.decode()

        assert "Люди на фото" in html
        assert person.public_name in html
        assert "тренер" in html
        assert "слева" in html

    def test_draft_person_link_is_shown_to_its_author(self, client, user, baseball):
        """Автор черновика видит ссылку на карточку и пометку статуса."""
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        person = PersonFactory(
            first_name="Сергей",
            last_name="Иванов",
            created_by=user,
            status=Status.DRAFT,
        )
        PhotoPersonFactory(photo=photo, person=person)
        client.force_login(user)

        html = client.get(_url(EDIT_URL, photo)).content.decode()

        # Подпись берётся из статуса: «не опубликован» врало бы для
        # отклонённого человека, у которого причина решения другая.
        assert person.get_status_display() in html
        assert f'href="{person.get_absolute_url()}"' in html

    def test_draft_person_of_other_author_has_no_link(
        self, client, user, other_user, baseball
    ):
        """Чужой черновик остаётся подписью: его страница отдаёт 404."""
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        person = PersonFactory(
            first_name="Сергей",
            last_name="Иванов",
            created_by=other_user,
            status=Status.DRAFT,
        )
        PhotoPersonFactory(photo=photo, person=person)
        client.force_login(user)

        html = client.get(_url(EDIT_URL, photo)).content.decode()

        assert person.public_name in html
        assert person.get_status_display() in html
        assert f'href="{person.get_absolute_url()}"' not in html

    def test_draft_person_link_is_shown_to_moderator(
        self, client, user, other_user, moderator, baseball
    ):
        """Модератор видит ссылку на черновик: страница ему открывается."""
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        person = PersonFactory(
            first_name="Сергей",
            last_name="Иванов",
            created_by=other_user,
            status=Status.DRAFT,
        )
        PhotoPersonFactory(photo=photo, person=person)
        client.force_login(moderator)

        html = client.get(_url(EDIT_URL, photo)).content.decode()

        assert f'href="{person.get_absolute_url()}"' in html

    def test_photo_detail_links_draft_person_for_author(self, client, user, baseball):
        """На странице фото автор черновика тоже попадает на его карточку."""
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        person = PersonFactory(
            first_name="Сергей",
            last_name="Иванов",
            created_by=user,
            status=Status.DRAFT,
        )
        PhotoPersonFactory(photo=photo, person=person)
        client.force_login(user)

        html = client.get(f"/photos/{photo.pk}/").content.decode()

        assert f'href="{person.get_absolute_url()}"' in html

    def test_photo_detail_hides_link_to_foreign_draft_person(
        self, client, user, other_user, baseball
    ):
        """Постороннему ссылка на чужой черновик на странице фото не нужна."""
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        person = PersonFactory(
            first_name="Сергей",
            last_name="Иванов",
            created_by=other_user,
            status=Status.DRAFT,
        )
        PhotoPersonFactory(photo=photo, person=person)
        client.force_login(user)

        html = client.get(f"/photos/{photo.pk}/").content.decode()

        assert person.public_name in html
        assert f'href="{person.get_absolute_url()}"' not in html

    def test_draft_person_explains_who_publishes(self, client, user, baseball):
        """Плашка «Черновик» не оставляет человека без объяснения.

        Модератор, который отметил человека на чужом фото, не увидит его
        в своей очереди: своего человека решает другой. Без подписи это
        выглядит как потерянная запись.
        """
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        person = PersonFactory(
            first_name="Сергей",
            last_name="Иванов",
            created_by=user,
            status=Status.DRAFT,
        )
        PhotoPersonFactory(photo=photo, person=person)
        client.force_login(user)

        html = client.get(_url(EDIT_URL, photo)).content.decode()

        assert "Черновик человека публикует модератор" in html

    def test_published_person_has_no_draft_note(self, client, user, baseball):
        """У опубликованных людей пояснение о черновике не показывается."""
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        PhotoPersonFactory(photo=photo, person=_published_person())
        client.force_login(user)

        html = client.get(_url(EDIT_URL, photo)).content.decode()

        assert "Черновик человека публикует модератор" not in html

    def test_add_form_is_on_edit_page(self, client, user, baseball):
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        client.force_login(user)

        html = client.get(_url(EDIT_URL, photo)).content.decode()

        assert 'id="person-options"' in html
        assert 'name="person_name"' in html
        assert "Завести нового человека" in html

    def test_people_block_goes_after_photo_form(self, client, user, baseball):
        """Блок людей не вкладывается в форму данных о снимке."""
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        client.force_login(user)

        html = client.get(_url(EDIT_URL, photo)).content.decode()
        form_start = html.index('class="photo-details__form"')
        form_end = html.index("</form>", form_start)

        assert html.index('class="people-block"') > form_end
        assert html.index('class="people-form"') > form_end

    def test_limit_replaces_form_with_note(self, client, user, baseball):
        """При пределе форма не показывается: сервис отказал бы."""
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        for _ in range(MAX_PHOTO_PEOPLE):
            PhotoPersonFactory(photo=photo)
        client.force_login(user)

        html = client.get(_url(EDIT_URL, photo)).content.decode()

        # Блок команд переиспользует класс `people-form`, поэтому форму
        # людей ищем по её адресу, а не по оформлению.
        assert _url(ADD_URL, photo) not in html
        assert f"не больше {MAX_PHOTO_PEOPLE} человек" in html

    def test_multi_team_edit_page_shows_team_choice(self, client, user, baseball):
        """На многокомандном снимке видно команду отметки и выбор."""
        primary = TeamFactory(sport=baseball)
        photo = PhotoFactory(uploaded_by=user, sport=baseball, team=primary)
        extra = TeamFactory(sport=baseball, name="Грин Сокс")
        PhotoTeam.objects.create(photo=photo, team=extra)
        person = _published_person(first_name="Сергей", last_name="Иванов")
        link = PhotoPersonFactory(photo=photo, person=person, team=extra)
        client.force_login(user)

        html = client.get(_url(EDIT_URL, photo)).content.decode()

        assert "person-list__team" in html
        assert 'name="team"' in html
        assert f'id="link-team-{link.pk}"' in html
        assert "Грин Сокс" in html

    def test_single_team_edit_page_has_no_team_choice(self, client, user, baseball):
        """На однокомандном снимке выбирать команду не из чего."""
        primary = TeamFactory(sport=baseball)
        photo = PhotoFactory(uploaded_by=user, sport=baseball, team=primary)
        person = _published_person(first_name="Сергей", last_name="Иванов")
        PhotoPersonFactory(photo=photo, person=person)
        client.force_login(user)

        html = client.get(_url(EDIT_URL, photo)).content.decode()

        assert 'name="team"' not in html
        assert "person-list__team" not in html

    def test_create_page_opens_for_author(self, client, user, baseball):
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        client.force_login(user)

        response = client.get(_url(NEW_URL, photo), {"name": "Сергей Иванов"})

        assert response.status_code == 200
        html = response.content.decode()
        assert "Новый человек" in html
        assert 'value="Сергей Иванов"' in html


class TestPhotoDetailPeopleLink:
    """Ссылка «Знаете, кто здесь?» на публичной странице фото."""

    def test_signed_in_user_sees_link_on_published_photo(self, client, baseball):
        photo = PhotoFactory(sport=baseball)
        client.force_login(UserFactory())

        html = client.get(f"/photos/{photo.pk}/").content.decode()

        assert "Люди на фото" in html
        assert "Пока никто не отмечен." in html
        assert "Знаете, кто здесь?" in html
        assert f"/photos/{photo.pk}/contribute/#photo-people" in html

    def test_anonymous_does_not_see_link(self, client, baseball):
        photo = PhotoFactory(sport=baseball)

        html = client.get(f"/photos/{photo.pk}/").content.decode()

        assert "Знаете, кто здесь?" not in html
        # Секции людей анониму нет, но пункт «Люди на фото» в блоке
        # «Чего не хватает» (6.3) виден: это призыв к вкладу, а не форма.
        assert 'id="photo-people"' not in html

    def test_multi_team_photo_shows_effective_team(self, client, baseball):
        """На публичной странице видно, из какой команды человек."""
        primary = TeamFactory(sport=baseball)
        photo = PhotoFactory(sport=baseball, team=primary)
        extra = TeamFactory(sport=baseball, name="Грин Сокс")
        PhotoTeam.objects.create(photo=photo, team=extra)
        person = _published_person(first_name="Сергей", last_name="Иванов")
        PhotoPersonFactory(photo=photo, person=person, team=extra)

        html = client.get(f"/photos/{photo.pk}/").content.decode()

        assert "person-list__team" in html
        assert "Грин Сокс" in html

    def test_single_team_photo_has_no_team_mark(self, client, baseball):
        """На однокомандном снимке лишней метки команды нет."""
        primary = TeamFactory(sport=baseball)
        photo = PhotoFactory(sport=baseball, team=primary)
        person = _published_person(first_name="Сергей", last_name="Иванов")
        PhotoPersonFactory(photo=photo, person=person)

        html = client.get(f"/photos/{photo.pk}/").content.decode()

        assert "person-list__team" not in html

    def test_author_does_not_see_link_on_draft(self, client, baseball):
        """Черновик не публичный: вклад со страницы фото ему не нужен."""
        photo = PhotoFactory(sport=baseball, status=Status.DRAFT)
        client.force_login(photo.uploaded_by)

        html = client.get(f"/photos/{photo.pk}/").content.decode()

        assert "Знаете, кто здесь?" not in html


class TestPhotoPeopleFlow:
    """Сквозной сценарий подэтапа: завести, отметить, снять."""

    def test_author_creates_marks_and_removes_person(self, client, user, baseball):
        """Весь путь автора за один проход: завести, снять, отметить снова."""
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        client.force_login(user)

        created = client.post(
            _url(NEW_URL, photo),
            {
                "first_name": "Сергей",
                "last_name": "Иванов",
                "name_visibility": NameVisibility.FULL,
                "role": "player",
                "alias": "Сережа Иванов",
            },
        )
        assert created.status_code == 302
        person = Person.objects.get(first_name="Сергей", last_name="Иванов")
        assert person.public_name in client.get(_url(EDIT_URL, photo)).content.decode()

        # Отметка создаётся вместе с человеком, поэтому повторный POST
        # по тому же имени отвечает «уже отмечен», а не меняет роль.
        link = PhotoPerson.objects.get(photo=photo, person=person)
        repeated = client.post(
            _url(ADD_URL, photo),
            {
                "person_name": "Сережа Иванов",
                "role": "coach",
                "next": _url(EDIT_URL, photo),
            },
            follow=True,
        )
        assert "уже отмечен" in repeated.content.decode()
        assert PhotoPerson.objects.filter(photo=photo, person=person).count() == 1

        removed = client.post(_url(REMOVE_URL, photo, link), follow=True)
        assert "Отметка снята" in removed.content.decode()

        added = client.post(
            _url(ADD_URL, photo),
            {
                "person_name": "Сережа Иванов",
                "role": "coach",
                "next": _url(EDIT_URL, photo),
            },
        )
        assert added.status_code == 302
        link = PhotoPerson.objects.get(photo=photo, person=person)
        assert link.role == PhotoPersonRole.COACH
        assert link.added_by == user

    def test_trusted_author_gets_published_person_with_link(self, client, baseball):
        """Доверенный автор публикует человека сразу, ссылка работает."""
        author = UserFactory(is_trusted=True)
        photo = PhotoFactory(uploaded_by=author, sport=baseball)
        client.force_login(author)

        client.post(
            _url(NEW_URL, photo),
            {
                "first_name": "Сергей",
                "last_name": "Иванов",
                "name_visibility": NameVisibility.FULL,
                "role": "player",
            },
        )

        person = Person.objects.get(first_name="Сергей", last_name="Иванов")
        assert person.status == Status.PUBLISHED
        html = client.get(_url(EDIT_URL, photo)).content.decode()
        assert person.get_absolute_url() in html

    def test_moderator_of_same_sport_marks_person(self, client, baseball):
        """Право на отметку — то же `can_edit_photo`, а не авторство."""
        photo = PhotoFactory(sport=baseball)
        person = _published_person(first_name="Сергей", last_name="Иванов")
        client.force_login(ModeratorFactory(moderated_sports=[baseball]))

        response = client.post(
            _url(ADD_URL, photo), {"person_name": "Иванов Сергей", "role": "player"}
        )

        assert response.status_code == 302
        assert PhotoPerson.objects.filter(photo=photo, person=person).exists()

    def test_hidden_person_is_not_in_suggestions(self, client, user, baseball):
        """Скрытого человека нет ни в подсказке, ни в резолве."""
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        PersonFactory(
            first_name="Скрытый",
            last_name="Человек",
            name_visibility=NameVisibility.HIDDEN,
            status=Status.PUBLISHED,
        )
        client.force_login(user)

        html = client.get(_url(EDIT_URL, photo)).content.decode()

        assert "Скрытый" not in html

    def test_hidden_person_marked_on_photo_is_not_offered_again(self):
        """Отмеченный скрытый человек не возвращается в кандидаты.

        Исключение `hidden` сильнее правила «уже отмеченные видны»: у такого
        человека нет публичной подписи, и предлагать его имя повторно нельзя.
        """
        author = UserFactory()
        photo = PhotoFactory(uploaded_by=author)
        hidden = PersonFactory(
            first_name="Скрытый",
            last_name="Человек",
            name_visibility=NameVisibility.HIDDEN,
            status=Status.PUBLISHED,
        )
        PhotoPersonFactory(photo=photo, person=hidden)

        offered = [option.person for option in person_options(photo, author)]

        assert hidden not in offered

    def test_hidden_person_variant_is_not_found(self):
        """Вариант имени скрытого человека тоже не ищется."""
        person = PersonFactory(
            first_name="Скрытый",
            last_name="Человек",
            name_visibility=NameVisibility.HIDDEN,
            status=Status.PUBLISHED,
        )
        PersonNameFactory(person=person, value="Скрытый Человек")
        photo = PhotoFactory()

        assert resolve_person(photo, None, "Скрытый Человек") == []


class TestPersonMergeFromForm:
    """Человек, заведённый из формы, сливается как любой другой."""

    def test_marked_person_merge_moves_link_to_target(self, baseball):
        """Отметка и вариант имени переезжают к канону при слиянии людей."""
        author = UserFactory()
        photo = PhotoFactory(uploaded_by=author, sport=baseball)
        created = create_person_for_photo(
            photo,
            Person(first_name="Алексей", last_name="Петров"),
            user=author,
            role=PhotoPersonRole.PLAYER,
            alias="Алеша Петров",
        )
        target = PersonFactory(
            first_name="Алексей", last_name="Петров", status=Status.PUBLISHED
        )

        created.merge_into(target)

        link = PhotoPerson.objects.get(photo=photo)
        assert link.person == target
        assert PersonName.objects.filter(person=target, value="Алеша Петров").exists()

    def test_merged_person_is_no_longer_offered(self, baseball):
        """После слияния человек из формы уходит из кандидатов."""
        author = UserFactory()
        photo = PhotoFactory(uploaded_by=author, sport=baseball)
        created = create_person_for_photo(
            photo,
            Person(first_name="Алексей", last_name="Петров"),
            user=author,
            role=PhotoPersonRole.PLAYER,
        )
        target = PersonFactory(
            first_name="Алексей", last_name="Петров", status=Status.PUBLISHED
        )

        created.merge_into(target)

        offered = [option.person for option in person_options(photo, author, "Петров")]

        assert target in offered
        assert created not in offered


class TestCommunityPeopleScenario:
    """Сквозной сценарий 6.2: вкладчик, модератор и права на снятие."""

    def test_contributor_flow_through_moderation(
        self, client, user, other_user, moderator, baseball
    ):
        """Отметка и новый человек проходят путь до публикации модератором."""
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        existing = _published_person(first_name="Сергей", last_name="Иванов")
        detail_url = f"/photos/{photo.pk}/"
        contribute_url = f"/photos/{photo.pk}/contribute/"

        # Другой вошедший открывает чужое опубликованное фото и находит
        # точку входа: знание «кто на снимке» есть не только у владельца.
        client.force_login(other_user)
        html = client.get(detail_url).content.decode()
        assert "Знаете, кто здесь?" in html
        assert contribute_url + "#photo-people" in html

        # Существующий человек отмечается сразу и помнит вкладчика.
        added = client.post(
            _url(ADD_URL, photo),
            {
                "person_name": existing.full_name,
                "role": "player",
                "next": contribute_url,
                "return_page": "contribute",
            },
        )
        assert added.status_code == 302
        assert added["Location"] == contribute_url
        link = PhotoPerson.objects.get(photo=photo, person=existing)
        assert link.added_by == other_user
        assert existing.public_name in client.get(detail_url).content.decode()

        # Новый человек от вкладчика — черновик без фамилии, даже если
        # подделанный POST прислал `full`.
        created = client.post(
            _url(NEW_URL, photo),
            {
                "first_name": "Пётр",
                "last_name": "Сидоров",
                "name_visibility": NameVisibility.FULL,
                "role": "player",
                "next": contribute_url,
            },
        )
        assert created.status_code == 302
        assert created["Location"] == contribute_url
        person = Person.objects.get(first_name="Пётр", last_name="Сидоров")
        assert person.status == Status.DRAFT
        assert person.name_visibility == NameVisibility.FIRST_NAME_ONLY
        assert person.created_by == other_user
        # Черновик виден на фото: его автору — ссылкой, остальным — подписью.
        html = client.get(detail_url).content.decode()
        assert person.public_name in html
        assert person.get_absolute_url() in html

        # Модератор находит черновик в очереди людей и публикует.
        client.force_login(moderator)
        queue_html = client.get(reverse("moderation:people")).content.decode()
        assert person.public_name in queue_html
        decided = client.post(
            reverse("moderation:person_decide", args=[person.pk]),
            {"action": "publish"},
        )
        assert decided.status_code == 302
        person.refresh_from_db()
        assert person.status == Status.PUBLISHED

        # После публикации ссылка на человека появляется на странице фото.
        client.force_login(other_user)
        html = client.get(detail_url).content.decode()
        assert person.get_absolute_url() in html

    def test_remove_rights_after_contribution(self, client, user, other_user, baseball):
        """Снять может автор и доверенный, но не обычный вкладчик."""
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        person = _published_person(first_name="Сергей", last_name="Иванов")
        link = PhotoPersonFactory(photo=photo, person=person)

        client.force_login(other_user)
        assert client.post(_url(REMOVE_URL, photo, link)).status_code == 404
        assert PhotoPerson.objects.filter(pk=link.pk).exists()

        client.force_login(user)
        removed = client.post(_url(REMOVE_URL, photo, link))
        assert removed.status_code == 302
        assert not PhotoPerson.objects.filter(pk=link.pk).exists()

        trusted_link = PhotoPersonFactory(photo=photo, person=person)
        client.force_login(UserFactory(is_trusted=True))
        assert client.post(_url(REMOVE_URL, photo, trusted_link)).status_code == 302
        assert not PhotoPerson.objects.filter(pk=trusted_link.pk).exists()

    def test_limit_message_does_not_create_person(
        self, client, user, other_user, baseball
    ):
        """При пределе человек не заводится, а сообщение объясняет отказ."""
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        for _ in range(MAX_PHOTO_PEOPLE):
            PhotoPersonFactory(photo=photo)
        client.force_login(other_user)

        response = client.post(
            _url(NEW_URL, photo),
            {"first_name": "Пётр", "last_name": "Сидоров", "role": "player"},
            follow=True,
        )

        assert f"не больше {MAX_PHOTO_PEOPLE} человек" in response.content.decode()
        assert not Person.objects.filter(
            first_name="Пётр", last_name="Сидоров"
        ).exists()

    def test_foreign_draft_is_closed_to_all_people_actions(
        self, client, user, other_user, baseball
    ):
        """Чужой черновик фото отвечает 404 на все три действия."""
        photo = PhotoFactory(uploaded_by=user, sport=baseball, status=Status.DRAFT)
        person = _published_person(first_name="Сергей", last_name="Иванов")
        link = PhotoPersonFactory(photo=photo, person=person)
        client.force_login(other_user)

        added = client.post(
            _url(ADD_URL, photo),
            {"person_name": person.full_name, "role": "player"},
        )
        assert added.status_code == 404
        assert client.get(_url(NEW_URL, photo)).status_code == 404
        assert client.post(_url(REMOVE_URL, photo, link)).status_code == 404
        assert PhotoPerson.objects.filter(pk=link.pk).exists()


LINK_EDIT_URL = "/photos/{pk}/people/{link}/edit/"
AVATAR_URL = "/people/{slug}/avatar/{photo}/"


def _avatar_url(person, photo):
    return AVATAR_URL.format(slug=person.slug, photo=photo.pk)


class TestPhotoPersonEdit:
    """Роль и позиция отметки: узкое право рядом со снятием.

    Роль по умолчанию «игрок» неверна для тренера и судьи на том же кадре,
    а переставлять отметку заново значит терять автора и историю.
    """

    def test_photo_author_edits_role_and_position(self, client, user, baseball):
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        person = _published_person(first_name="Сергей", last_name="Иванов")
        link = PhotoPersonFactory(photo=photo, person=person)
        client.force_login(user)

        response = client.post(
            _url(LINK_EDIT_URL, photo, link),
            {"role": PhotoPersonRole.COACH, "position": "слева второй", "note": ""},
        )

        assert response.status_code == 302
        link.refresh_from_db()
        assert link.role == PhotoPersonRole.COACH
        assert link.position == "слева второй"

    def test_photo_author_changes_link_team(self, client, user, baseball):
        """Явная команда отметки меняется и возвращается к основной."""
        primary = TeamFactory(sport=baseball)
        photo = PhotoFactory(uploaded_by=user, sport=baseball, team=primary)
        extra = TeamFactory(sport=baseball, name="Грин Сокс")
        PhotoTeam.objects.create(photo=photo, team=extra)
        person = _published_person(first_name="Сергей", last_name="Иванов")
        link = PhotoPersonFactory(photo=photo, person=person)
        client.force_login(user)

        url = _url(LINK_EDIT_URL, photo, link)
        client.post(
            url,
            {"role": PhotoPersonRole.PLAYER, "team": extra.pk, "position": ""},
        )
        link.refresh_from_db()
        assert link.team == extra

        client.post(
            url,
            {"role": PhotoPersonRole.PLAYER, "team": "", "position": ""},
        )
        link.refresh_from_db()
        assert link.team is None

    def test_person_who_added_link_edits_on_foreign_photo(self, client, baseball):
        """Добавивший отметку знает кадр лучше, чем владелец альбома."""
        photo = PhotoFactory(sport=baseball, status=Status.PUBLISHED)
        person = _published_person(first_name="Пётр", last_name="Сидоров")
        contributor = UserFactory()
        link = PhotoPersonFactory(photo=photo, person=person, added_by=contributor)
        client.force_login(contributor)

        response = client.post(
            _url(LINK_EDIT_URL, photo, link),
            {"role": PhotoPersonRole.UMPIRE, "position": "", "note": ""},
        )

        assert response.status_code == 302
        link.refresh_from_db()
        assert link.role == PhotoPersonRole.UMPIRE

    def test_moderator_of_other_sport_gets_404(self, client, baseball, softball):
        photo = PhotoFactory(sport=softball, status=Status.PUBLISHED)
        person = _published_person(first_name="Илья", last_name="Ким")
        link = PhotoPersonFactory(photo=photo, person=person)
        client.force_login(ModeratorFactory(moderated_sports=[baseball]))

        response = client.post(
            _url(LINK_EDIT_URL, photo, link),
            {"role": PhotoPersonRole.COACH, "position": "", "note": ""},
        )

        assert response.status_code == 404
        link.refresh_from_db()
        assert link.role == PhotoPersonRole.PLAYER

    def test_stranger_gets_404(self, client, other_user, baseball):
        photo = PhotoFactory(sport=baseball, status=Status.PUBLISHED)
        person = _published_person(first_name="Олег", last_name="Белов")
        link = PhotoPersonFactory(photo=photo, person=person)
        client.force_login(other_user)

        response = client.post(
            _url(LINK_EDIT_URL, photo, link),
            {"role": PhotoPersonRole.COACH, "position": "", "note": ""},
        )

        assert response.status_code == 404

    def test_link_of_another_photo_gets_404(self, client, user, baseball):
        """Номер связи угадывается по порядку: ищем её вместе с фото."""
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        other_photo = PhotoFactory(uploaded_by=user, sport=baseball)
        person = _published_person(first_name="Анна", last_name="Райт")
        foreign_link = PhotoPersonFactory(photo=other_photo, person=person)
        client.force_login(user)

        response = client.post(
            _url(LINK_EDIT_URL, photo, foreign_link),
            {"role": PhotoPersonRole.COACH, "position": "", "note": ""},
        )

        assert response.status_code == 404
        foreign_link.refresh_from_db()
        assert foreign_link.role == PhotoPersonRole.PLAYER

    def test_get_is_not_allowed(self, client, user, baseball):
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        link = PhotoPersonFactory(photo=photo)
        client.force_login(user)

        assert client.get(_url(LINK_EDIT_URL, photo, link)).status_code == 405

    def test_anonymous_post_goes_to_login(self, client, baseball):
        photo = PhotoFactory(sport=baseball, status=Status.PUBLISHED)
        link = PhotoPersonFactory(photo=photo)

        response = client.post(
            _url(LINK_EDIT_URL, photo, link),
            {"role": PhotoPersonRole.COACH, "position": "", "note": ""},
        )

        assert response.status_code == 302
        assert response.url.startswith(LOGIN_URL)


class TestPersonAvatar:
    """Главное фото: витрину карточки меняет узкий круг."""

    def test_author_sets_avatar_from_marked_photo(self, client, user, baseball):
        person = PersonFactory(created_by=user, status=Status.PUBLISHED)
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        PhotoPersonFactory(photo=photo, person=person)
        client.force_login(user)

        response = client.post(_avatar_url(person, photo))

        assert response.status_code == 302
        person.refresh_from_db()
        assert person.avatar_id == photo.pk

    def test_moderator_sets_avatar(self, client, moderator, baseball):
        person = PersonFactory(status=Status.PUBLISHED)
        photo = PhotoFactory(sport=baseball)
        PhotoPersonFactory(photo=photo, person=person)
        client.force_login(moderator)

        response = client.post(_avatar_url(person, photo))

        assert response.status_code == 302
        person.refresh_from_db()
        assert person.avatar_id == photo.pk

    def test_photo_without_the_person_does_not_become_avatar(
        self, client, user, baseball
    ):
        """Чужое лицо в витрине карточки — хуже, чем никакого."""
        person = PersonFactory(created_by=user, status=Status.PUBLISHED)
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        client.force_login(user)

        response = client.post(_avatar_url(person, photo), follow=True)

        person.refresh_from_db()
        assert person.avatar_id is None
        assert "не отмечен" in response.content.decode()

    def test_deleted_photo_is_not_set(self, client, user, baseball):
        from django.utils import timezone

        person = PersonFactory(created_by=user, status=Status.PUBLISHED)
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        PhotoPersonFactory(photo=photo, person=person)
        Photo.objects.filter(pk=photo.pk).update(deleted_at=timezone.now())
        client.force_login(user)

        response = client.post(_avatar_url(person, photo))

        assert response.status_code == 302
        person.refresh_from_db()
        assert person.avatar_id is None

    def test_stranger_gets_404(self, client, other_user, baseball):
        person = PersonFactory(status=Status.PUBLISHED)
        photo = PhotoFactory(sport=baseball)
        PhotoPersonFactory(photo=photo, person=person)
        client.force_login(other_user)

        response = client.post(_avatar_url(person, photo))

        assert response.status_code == 404
        person.refresh_from_db()
        assert person.avatar_id is None

    def test_trusted_sets_avatar_on_published_person_only(
        self, client, trusted_user, baseball
    ):
        published = PersonFactory(status=Status.PUBLISHED)
        draft = PersonFactory(status=Status.DRAFT, created_by=UserFactory())
        photo = PhotoFactory(sport=baseball, status=Status.PUBLISHED)
        PhotoPersonFactory(photo=photo, person=published)
        PhotoPersonFactory(photo=photo, person=draft)
        client.force_login(trusted_user)

        assert client.post(_avatar_url(published, photo)).status_code == 302
        assert client.post(_avatar_url(draft, photo)).status_code == 404
        published.refresh_from_db()
        draft.refresh_from_db()
        assert published.avatar_id == photo.pk
        assert draft.avatar_id is None

    def test_trusted_cannot_set_avatar_with_live_owner(
        self, client, trusted_user, baseball
    ):
        """Живой владелец карточки: посторонний витрину не переставляет."""
        person = PersonFactory(status=Status.PUBLISHED)
        owner = UserFactory()
        owner.person = person
        owner.save(update_fields=["person"])
        photo = PhotoFactory(sport=baseball, status=Status.PUBLISHED)
        PhotoPersonFactory(photo=photo, person=person)
        client.force_login(trusted_user)

        response = client.post(_avatar_url(person, photo))

        assert response.status_code == 404
        person.refresh_from_db()
        assert person.avatar_id is None

    def test_anonymous_post_goes_to_login(self, client, baseball):
        person = PersonFactory(status=Status.PUBLISHED)
        photo = PhotoFactory(sport=baseball)

        response = client.post(_avatar_url(person, photo))

        assert response.status_code == 302
        assert response.url.startswith(LOGIN_URL)

    def test_get_is_not_allowed(self, client, user, baseball):
        person = PersonFactory(created_by=user, status=Status.PUBLISHED)
        photo = PhotoFactory(sport=baseball)
        client.force_login(user)

        assert client.get(_avatar_url(person, photo)).status_code == 405

    def test_same_photo_reports_it_is_already_main(self, client, user, baseball):
        person = PersonFactory(created_by=user, status=Status.PUBLISHED)
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        PhotoPersonFactory(photo=photo, person=person)
        person.avatar = photo
        person.save(update_fields=["avatar", "updated_at"])
        client.force_login(user)

        response = client.post(_avatar_url(person, photo), follow=True)

        assert "уже главное" in response.content.decode()


class TestPeopleBlockRights:
    """Блок людей на страницах правки и дополнения.

    Кнопки правки отметки и главного фото стоят только у того, кому
    сервис разрешил действие: шаблон печатает готовый набор номеров.
    """

    def test_author_sees_edit_and_avatar_buttons(self, client, user, baseball):
        person = PersonFactory(created_by=user, status=Status.PUBLISHED)
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        link = PhotoPersonFactory(photo=photo, person=person)
        client.force_login(user)

        html = client.get(_url(EDIT_URL, photo)).content.decode()

        assert _url(LINK_EDIT_URL, photo, link) in html
        assert _avatar_url(person, photo) in html

    def test_stranger_on_contribute_page_sees_no_buttons(
        self, client, other_user, baseball
    ):
        person = PersonFactory(status=Status.PUBLISHED)
        photo = PhotoFactory(sport=baseball, status=Status.PUBLISHED)
        link = PhotoPersonFactory(photo=photo, person=person)
        client.force_login(other_user)

        html = client.get(_url("/photos/{pk}/contribute/", photo)).content.decode()

        assert _url(LINK_EDIT_URL, photo, link) not in html
        assert _avatar_url(person, photo) not in html

    def test_current_avatar_is_marked_and_not_offered(self, client, user, baseball):
        person = PersonFactory(created_by=user, status=Status.PUBLISHED)
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        PhotoPersonFactory(photo=photo, person=person)
        person.avatar = photo
        person.save(update_fields=["avatar", "updated_at"])
        client.force_login(user)

        html = client.get(_url(EDIT_URL, photo)).content.decode()

        assert "Главное фото" in html
        assert _avatar_url(person, photo) not in html


def _multi_team_photo():
    """Фото с основной и дополнительной командой."""
    primary = TeamFactory(name="Основная")
    extra = TeamFactory(name="Дополнительная")
    photo = PhotoFactory(team=primary)
    PhotoTeam.objects.create(photo=photo, team=extra)
    return photo, primary, extra


def test_person_form_hides_team_on_single_team_photo():
    """На однокомандном снимке выбора команды нет."""
    photo = PhotoFactory(team=TeamFactory())

    form = PhotoPersonForm(photo=photo, user=None)

    assert "team" not in form.fields


def test_person_form_shows_team_on_multi_team_photo():
    """На многокомандном снимке поле предлагает команды снимка."""
    photo, primary, extra = _multi_team_photo()

    form = PhotoPersonForm(photo=photo, user=None)

    assert "team" in form.fields
    assert set(form.fields["team"].queryset) == {primary, extra}


def test_person_form_saves_primary_team_as_none():
    """Пустое значение — основная команда снимка, хранится как `None`."""
    person = PersonFactory(
        first_name="Сергей", last_name="Иванов", status=Status.PUBLISHED
    )
    photo, _primary, _extra = _multi_team_photo()

    form = PhotoPersonForm(
        data={"person_name": person.public_name, "role": "player", "team": ""},
        photo=photo,
        user=None,
    )

    assert form.is_valid()
    assert form.cleaned_data["team"] is None


def test_person_form_saves_extra_team():
    """Явная команда снимка остаётся в `cleaned_data`."""
    person = PersonFactory(
        first_name="Сергей", last_name="Иванов", status=Status.PUBLISHED
    )
    photo, _primary, extra = _multi_team_photo()

    form = PhotoPersonForm(
        data={"person_name": person.public_name, "role": "player", "team": extra.pk},
        photo=photo,
        user=None,
    )

    assert form.is_valid()
    assert form.cleaned_data["team"] == extra


def test_person_form_rejects_foreign_team():
    """Команда, которой нет на снимке, — ошибка поля."""
    person = PersonFactory(
        first_name="Сергей", last_name="Иванов", status=Status.PUBLISHED
    )
    photo, _primary, _extra = _multi_team_photo()
    foreign = TeamFactory(name="Чужая")

    form = PhotoPersonForm(
        data={"person_name": person.public_name, "role": "player", "team": foreign.pk},
        photo=photo,
        user=None,
    )

    assert not form.is_valid()
    assert "team" in form.errors


def test_create_form_hides_team_without_photo():
    """Без фото отметки нет, и поле команды убирается."""
    form = PersonCreateForm(photo=None, user=None)

    assert "team" not in form.fields


def test_create_form_shows_team_on_multi_team_photo():
    """При нескольких командах снимка новая отметка выбирает команду."""
    photo, _primary, extra = _multi_team_photo()

    form = PersonCreateForm(
        data={
            "first_name": "Пётр",
            "last_name": "Сидоров",
            "role": "player",
            "team": extra.pk,
        },
        photo=photo,
        user=None,
    )

    assert "team" in form.fields
    assert form.is_valid()
    assert form.cleaned_data["team"] == extra


def test_edit_form_hides_team_on_single_team_photo():
    """На однокомандном снимке правка отметки не спрашивает команду."""
    photo = PhotoFactory(team=TeamFactory())
    link = PhotoPersonFactory(photo=photo)

    form = PhotoPersonEditForm(instance=link, photo=photo)

    assert "team" not in form.fields


def test_edit_form_initial_is_explicit_team():
    """Начальное значение — явная команда отметки, а не эффективная."""
    photo, primary, extra = _multi_team_photo()
    link = PhotoPersonFactory(photo=photo, team=extra)

    form = PhotoPersonEditForm(instance=link, photo=photo)

    assert "team" in form.fields
    assert form.initial["team"] == extra.pk


def test_edit_form_changes_team():
    """POST правки сохраняет выбранную команду отметки."""
    photo, _primary, extra = _multi_team_photo()
    link = PhotoPersonFactory(photo=photo)

    form = PhotoPersonEditForm(
        data={"role": "coach", "team": extra.pk, "position": "", "note": ""},
        instance=link,
        photo=photo,
    )

    assert form.is_valid()
    form.save()
    link.refresh_from_db()
    assert link.team == extra
    assert link.role == "coach"


def test_edit_form_rejects_foreign_team():
    """Чужая команда в правке отметки — ошибка поля."""
    photo, _primary, _extra = _multi_team_photo()
    link = PhotoPersonFactory(photo=photo)
    foreign = TeamFactory(name="Чужая")

    form = PhotoPersonEditForm(
        data={"role": "player", "team": foreign.pk, "position": "", "note": ""},
        instance=link,
        photo=photo,
    )

    assert not form.is_valid()
    assert "team" in form.errors
