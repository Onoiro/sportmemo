"""Тесты страницы человека.

Проверяем поведение, а не вёрстку: кто видит страницу, что попадает
в фотографии, команды и варианты имён. Отдельное внимание — приватности:
фамилия несовершеннолетних не должна встречаться в ответе нигде.
"""

from urllib.parse import parse_qs, urlsplit

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.catalog.models import (
    NameKind,
    NameVisibility,
    Person,
    PersonName,
    Team,
    TeamMembership,
)
from apps.core.models import Status
from apps.moderation.models import PersonClaim, PersonClaimStatus
from tests.factories import PersonClaimFactory, PhotoFactory, PhotoPersonFactory
from tests.utils import publish_with_attributes

pytestmark = pytest.mark.django_db


def make_person(user, first_name="Иван", last_name="Смирнов", **kwargs):
    """Человек с предсказуемым именем; по умолчанию — опубликован."""
    kwargs.setdefault("status", Status.PUBLISHED)
    return Person.objects.create(
        first_name=first_name,
        last_name=last_name,
        created_by=user,
        **kwargs,
    )


def make_team(baseball, user, name="Соколы", **kwargs):
    kwargs.setdefault("status", Status.PUBLISHED)
    return Team.objects.create(
        sport=baseball,
        name=name,
        created_by=user,
        **kwargs,
    )


@pytest.fixture
def person(user):
    """Опубликованный человек: большинству тестов нужна открытая страница."""
    return make_person(user)


@pytest.fixture
def draft_person(user):
    """Человек-черновик: страницу видят только автор и модератор."""
    return make_person(user, status=Status.DRAFT)


class TestPersonDetailAccess:
    def test_opens_anonymously_for_published(self, client, person):
        response = client.get(person.get_absolute_url())

        assert response.status_code == 200
        assert person.public_name in response.content.decode()

    def test_draft_is_404_for_anonymous(self, client, draft_person):
        assert client.get(draft_person.get_absolute_url()).status_code == 404

    def test_draft_is_404_for_stranger(self, client, draft_person, other_user):
        client.force_login(other_user)

        assert client.get(draft_person.get_absolute_url()).status_code == 404

    def test_draft_is_shown_to_author(self, client, draft_person, user):
        client.force_login(user)

        html = client.get(draft_person.get_absolute_url()).content.decode()

        assert "Не опубликовано" in html

    def test_draft_is_shown_to_moderator(self, client, draft_person, moderator):
        client.force_login(moderator)

        assert client.get(draft_person.get_absolute_url()).status_code == 200

    def test_hidden_is_404_for_anonymous(self, client, person):
        person.hide()

        assert client.get(person.get_absolute_url()).status_code == 404

    def test_deleted_is_404_for_author(self, client, person, user):
        person.soft_delete()
        client.force_login(user)

        assert client.get(person.get_absolute_url()).status_code == 404

    def test_merged_is_404(self, client, user):
        target = make_person(user, "Пётр", "Канонов")
        source = make_person(user, "Пётр", "Дубликатов")
        source.merge_into(target)

        assert client.get(source.get_absolute_url()).status_code == 404

    def test_unknown_slug_is_404(self, client):
        url = reverse("catalog:person_detail", args=["нет-такой"])

        assert client.get(url).status_code == 404

    def test_rejects_post(self, client, person):
        assert client.post(person.get_absolute_url()).status_code == 405

    def test_cyrillic_slug_opens(self, client, user):
        person = make_person(user, "Иван", "Смирнов", slug="иван-смирнов")

        response = client.get(person.get_absolute_url())

        assert response.status_code == 200
        assert person.public_name in response.content.decode()


class TestPersonNamePrivacy:
    """Фамилия несовершеннолетних не публикуется ни в одном месте страницы."""

    def test_full_name_is_shown(self, client, user):
        person = make_person(user, "Алексей", "Громов")

        html = client.get(person.get_absolute_url()).content.decode()

        assert "Громов" in html

    def test_first_name_only_hides_last_name_everywhere(self, client, user):
        person = make_person(
            user,
            "Кирилл",
            "Прохоров",
            name_visibility=NameVisibility.FIRST_NAME_ONLY,
        )

        html = client.get(person.get_absolute_url()).content.decode()

        assert "Кирилл П." in html
        assert "Прохоров" not in html

    def test_hidden_name_shows_neutral_label(self, client, user):
        person = make_person(
            user,
            "Станислав",
            "Юдин",
            name_visibility=NameVisibility.HIDDEN,
        )

        html = client.get(person.get_absolute_url()).content.decode()

        assert "Имя не указано" in html
        assert "Станислав" not in html
        assert "Юдин" not in html

    def test_hidden_person_page_still_opens_with_photos(self, client, user):
        """Скрытое имя не скрывает связи: фото и команды на месте."""
        person = make_person(
            user,
            "Станислав",
            "Юдин",
            name_visibility=NameVisibility.HIDDEN,
        )
        photo = PhotoFactory(title="Кадр со скрытым человеком")
        photo.photo_persons.create(person=person)

        response = client.get(person.get_absolute_url())

        assert response.status_code == 200
        assert photo.title in response.content.decode()

    def test_display_name_is_not_leaked(self, client, user):
        """`display_name` содержит полную фамилию: в разметку он не идёт."""
        person = make_person(
            user,
            "Кирилл",
            "Прохоров",
            name_visibility=NameVisibility.FIRST_NAME_ONLY,
        )

        assert person.display_name == "Кирилл Прохоров"

        html = client.get(person.get_absolute_url()).content.decode()

        assert "Прохоров" not in html


class TestPersonAvatar:
    """Инициалы вместо пустого места и приватность фамилии в них."""

    def test_full_name_shows_two_initials(self, client, user):
        person = make_person(user, "Алексей", "Громов")

        html = client.get(person.get_absolute_url()).content.decode()

        assert "person-avatar--initials" in html
        assert ">АГ<" in html
        assert "person-avatar--tone-" in html

    def test_first_name_only_shows_initial_of_last_name_only(self, client, user):
        person = make_person(
            user,
            "Кирилл",
            "Прохоров",
            name_visibility=NameVisibility.FIRST_NAME_ONLY,
        )

        html = client.get(person.get_absolute_url()).content.decode()

        assert ">КП<" in html
        assert "Прохоров" not in html

    def test_hidden_name_uses_icon(self, client, user):
        person = make_person(
            user,
            "Станислав",
            "Юдин",
            name_visibility=NameVisibility.HIDDEN,
        )

        html = client.get(person.get_absolute_url()).content.decode()

        assert "person-avatar--icon" in html
        assert "person-avatar--initials" not in html
        assert "Станислав" not in html
        assert "Юдин" not in html


class TestPersonNameVariants:
    def test_variants_are_shown_for_full_name(self, client, user):
        person = make_person(user, "Игорь", "Веселов")
        PersonName.objects.create(
            person=person, value="Весельчак", kind=NameKind.NICKNAME
        )

        html = client.get(person.get_absolute_url()).content.decode()

        assert "Весельчак" in html
        assert "прозвище" in html

    @pytest.mark.parametrize(
        "visibility", [NameVisibility.FIRST_NAME_ONLY, NameVisibility.HIDDEN]
    )
    def test_variants_are_hidden_for_narrow_names(self, client, user, visibility):
        person = make_person(user, "Кирилл", "Прохоров", name_visibility=visibility)
        PersonName.objects.create(
            person=person, value="Секретное прозвище", kind=NameKind.NICKNAME
        )

        response = client.get(person.get_absolute_url())
        html = response.content.decode()

        assert response.context["name_variants"] == []
        assert "Секретное прозвище" not in html
        assert "Также известен как" not in html

    def test_no_variants_section_when_empty(self, client, user):
        person = make_person(user, "Игорь", "Веселов")

        html = client.get(person.get_absolute_url()).content.decode()

        assert "Также известен как" not in html

    def test_alt_spelling_is_called_other_name_or_nickname(self, client, user):
        """Вариант из поля «Другие имена» не «другое написание»."""
        person = make_person(user, "Игорь", "Веселов")
        PersonName.objects.create(
            person=person, value="Игорёк", kind=NameKind.ALT_SPELLING
        )

        html = client.get(person.get_absolute_url()).content.decode()

        assert "другое имя или прозвище" in html
        assert "другое написание" not in html


class TestPersonHeroPhoto:
    def test_visible_avatar_is_shown(self, client, user):
        person = make_person(user)
        avatar = PhotoFactory(title="Главное фото человека")
        person.avatar = avatar
        person.save()

        response = client.get(person.get_absolute_url())

        assert response.context["hero_photo"] == avatar

    def test_avatar_without_rights_is_shown(self, client, user):
        """Права проверяет автор: флаг видимость не меняет."""
        person = make_person(user)
        avatar = PhotoFactory(rights_confirmed=False)
        person.avatar = avatar
        person.save()

        response = client.get(person.get_absolute_url())

        assert response.context["hero_photo"] == avatar

    def test_draft_avatar_falls_back_to_first_photo(self, client, user):
        person = make_person(user)
        person.avatar = PhotoFactory(status=Status.DRAFT)
        person.save()
        photo = PhotoFactory(title="Видимое фото вместо черновика")
        photo.photo_persons.create(person=person)

        response = client.get(person.get_absolute_url())

        assert response.context["hero_photo"] == photo

    def test_visible_avatar_is_shown_as_image(self, client, user):
        person = make_person(user)
        person.avatar = PhotoFactory()
        person.save()

        html = client.get(person.get_absolute_url()).content.decode()

        assert '<img class="person-avatar"' in html

    def test_no_photos_gives_initials_avatar(self, client, user):
        person = make_person(user)

        response = client.get(person.get_absolute_url())
        html = response.content.decode()

        assert response.context["hero_photo"] is None
        assert "person-avatar--initials" in html
        assert ">ИС<" in html
        assert "person-header__placeholder" not in html

    def test_no_photos_asks_to_upload(self, client, user):
        person = make_person(user)

        html = client.get(person.get_absolute_url()).content.decode()

        assert "Фотографий пока нет" in html
        assert "Есть фото с этим человеком? Загрузите в архив." in html
        assert reverse("photos:photo_upload") in html


class TestPersonPhotos:
    def test_shows_only_visible_photos(self, client, person):
        shown = PhotoFactory(title="Видимое фото человека")
        shown.photo_persons.create(person=person)
        draft = PhotoFactory(title="Черновик фото", status=Status.DRAFT)
        draft.photo_persons.create(person=person)
        deleted = PhotoFactory(title="Удалённое фото человека")
        deleted.photo_persons.create(person=person)
        deleted.soft_delete()
        PhotoFactory(title="Чужое фото")

        html = client.get(person.get_absolute_url()).content.decode()

        assert shown.title in html
        for title in (
            "Черновик фото",
            "Удалённое фото человека",
            "Чужое фото",
        ):
            assert title not in html

    def test_photo_without_rights_is_shown(self, client, person):
        """Права проверяет автор: исторический флаг видимость не меняет."""
        photo = PhotoFactory(title="Без прав", rights_confirmed=False)
        photo.photo_persons.create(person=person)

        html = client.get(person.get_absolute_url()).content.decode()

        assert photo.title in html

    def test_gallery_paginates_person_photos(self, client, person):
        for _ in range(25):
            photo = PhotoFactory()
            photo.photo_persons.create(person=person)

        html = client.get(person.get_absolute_url()).content.decode()

        assert "Постраничная навигация" in html
        assert 'href="?page=2"' in html

    def test_no_photo_section_when_no_photos(self, client, person):
        html = client.get(person.get_absolute_url()).content.decode()

        # Проверяем заголовок, а не слово: «Фотографии» есть ещё в блоке
        # «Чего не хватает», и он не делает секцию непустой.
        assert ">Фотографии</h2>" not in html


class TestPersonMemberships:
    def test_shows_team_role_and_years(self, client, person, baseball, user):
        team = make_team(baseball, user, "Соколы")
        TeamMembership.objects.create(
            team=team,
            person=person,
            role="coach",
            year_from=1983,
            year_to=1989,
            position="тренер",
        )

        html = client.get(person.get_absolute_url()).content.decode()

        assert "Соколы" in html
        assert "тренер" in html
        assert "1983" in html
        assert "1989" in html

    def test_published_team_is_linked(self, client, person, baseball, user):
        team = make_team(baseball, user, "Соколы")
        TeamMembership.objects.create(team=team, person=person, year_from=1983)

        html = client.get(person.get_absolute_url()).content.decode()

        assert team.get_absolute_url() in html

    def test_draft_team_is_shown_without_link(self, client, person, baseball, user):
        team = make_team(baseball, user, "Степные орлы", status=Status.DRAFT)
        TeamMembership.objects.create(team=team, person=person, year_from=2005)

        html = client.get(person.get_absolute_url()).content.decode()

        assert "Степные орлы" in html
        assert team.get_absolute_url() not in html

    @pytest.mark.parametrize(
        "kwargs,expected",
        [
            ({"year_from": 1994, "year_to": 1998}, "1994 — 1998"),
            ({"year_from": 1994}, "с 1994"),
            ({"year_to": 1998}, "до 1998"),
            ({}, "год не указан"),
        ],
    )
    def test_year_labels(self, client, person, baseball, user, kwargs, expected):
        team = make_team(baseball, user, "Соколы")
        TeamMembership.objects.create(team=team, person=person, **kwargs)

        html = client.get(person.get_absolute_url()).content.decode()

        assert expected in html

    def test_no_career_section_when_empty(self, client, person):
        html = client.get(person.get_absolute_url()).content.decode()

        assert "Карьера" not in html

    def test_same_role_and_position_years_are_merged(
        self, client, person, baseball, user
    ):
        """Два членства с одной ролью и позицией читаются одной строкой."""
        team = make_team(baseball, user, "СКВ")
        for year in (2010, 2009):
            TeamMembership.objects.create(
                team=team,
                person=person,
                year_from=year,
                year_to=year,
                role="player",
                position="pitcher",
            )

        response = client.get(person.get_absolute_url())
        rows = response.context["career_entries"][0].membership_rows

        assert len(rows) == 1
        assert rows[0].years_label == "2009 — 2010"
        assert "2009 — 2010" in response.content.decode()

    def test_different_positions_are_not_merged(self, client, person, baseball, user):
        team = make_team(baseball, user, "СКВ")
        for year, position in ((2010, "pitcher"), (2009, "catcher")):
            TeamMembership.objects.create(
                team=team,
                person=person,
                year_from=year,
                year_to=year,
                role="player",
                position=position,
            )

        response = client.get(person.get_absolute_url())
        rows = response.context["career_entries"][0].membership_rows

        assert len(rows) == 2

    def test_open_period_keeps_its_label(self, client, person, baseball, user):
        """«С 2009» и диапазон не превращаются в перечень лет."""
        team = make_team(baseball, user, "СКВ")
        TeamMembership.objects.create(
            team=team,
            person=person,
            year_from=2010,
            year_to=2010,
            role="player",
            position="pitcher",
        )
        TeamMembership.objects.create(
            team=team, person=person, year_from=2009, role="player", position="pitcher"
        )
        TeamMembership.objects.create(
            team=team,
            person=person,
            year_from=2005,
            year_to=2008,
            role="player",
            position="pitcher",
        )

        response = client.get(person.get_absolute_url())
        rows = response.context["career_entries"][0].membership_rows

        assert len(rows) == 1
        assert "2005 — 2008" in rows[0].years_label
        assert "с 2009" in rows[0].years_label
        assert rows[0].years_label.index("2005 — 2008") < rows[0].years_label.index(
            "с 2009"
        )

    def test_ranges_are_ordered_oldest_first(self, client, person, baseball, user):
        """Периоды одной строки идут от ранних к поздним."""
        team = make_team(baseball, user, "Москвич")
        for year_from, year_to in ((2014, 2015), (1988, 1993)):
            TeamMembership.objects.create(
                team=team,
                person=person,
                year_from=year_from,
                year_to=year_to,
                role="player",
                position="pitcher",
            )

        response = client.get(person.get_absolute_url())
        rows = response.context["career_entries"][0].membership_rows

        assert len(rows) == 1
        assert rows[0].years_label == "1988 — 1993, 2014 — 2015"


class TestPersonCareer:
    """Блок «Карьера»: членства и факты со снимков в одной строке команды.

    Снимок уже рассказывает «СКВ, 2010», и факт не должен теряться, пока
    команду не подтвердили членством. В `bio` это не пишется: свободное
    слово принадлежит человеку, а производное пересчитывается после каждого
    нового фото.
    """

    def test_photo_team_and_year_are_shown(self, client, person, baseball, user):
        team = make_team(baseball, user, "СКВ")
        photo = PhotoFactory(team=team, year=2010)
        PhotoPersonFactory(photo=photo, person=person)

        html = client.get(person.get_absolute_url()).content.decode()

        assert "Карьера" in html
        assert "По снимкам архива" not in html
        assert "СКВ" in html
        assert "2010" in html

    def test_career_is_shown_without_memberships(self, client, person, baseball, user):
        team = make_team(baseball, user, "СКВ")
        photo = PhotoFactory(team=team, year=2010)
        PhotoPersonFactory(photo=photo, person=person)

        html = client.get(person.get_absolute_url()).content.decode()

        assert "Карьера" in html
        assert "Биография" not in html

    def test_role_is_shown_except_player(self, client, person, baseball, user):
        team = make_team(baseball, user, "СКВ")
        photo = PhotoFactory(team=team, year=2010)
        PhotoPersonFactory(photo=photo, person=person, role="coach")

        html = client.get(person.get_absolute_url()).content.decode()

        assert "тренер" in html

    def test_player_role_is_not_noisy(self, client, person, baseball, user):
        team = make_team(baseball, user, "СКВ")
        photo = PhotoFactory(team=team, year=2010)
        PhotoPersonFactory(photo=photo, person=person, role="player")

        html = client.get(person.get_absolute_url()).content.decode()

        assert "игрок" not in html

    def test_draft_team_from_photo_has_no_link(self, client, person, baseball, user):
        """Снимок подтверждает черновик, но страницы у команды ещё нет."""
        team = make_team(baseball, user, "Москвич", status=Status.DRAFT)
        photo = PhotoFactory(team=team, year=2015)
        PhotoPersonFactory(photo=photo, person=person)

        html = client.get(person.get_absolute_url()).content.decode()

        assert "Москвич" in html
        assert team.get_absolute_url() not in html

    def test_confirmed_team_is_not_repeated(self, client, person, baseball, user):
        """Команда из членства и снимков показывается один раз."""
        team = make_team(baseball, user, "СКВ")
        TeamMembership.objects.create(team=team, person=person, year_from=2009)
        photo = PhotoFactory(team=team, year=2010)
        PhotoPersonFactory(photo=photo, person=person)

        response = client.get(person.get_absolute_url())
        html = response.content.decode()

        entries = response.context["career_entries"]
        assert len(entries) == 1
        assert entries[0].team == team
        assert "По снимкам архива" not in html
        assert html.count(">СКВ</a>") + html.count(">СКВ</span>") == 1

    def test_confirmed_team_keeps_photo_years(self, client, person, baseball, user):
        """Снимок вне диапазона членства показывается отдельно."""
        team = make_team(baseball, user, "СКВ")
        TeamMembership.objects.create(
            team=team, person=person, year_from=2009, year_to=2010
        )
        for year in (2010, 2015):
            photo = PhotoFactory(team=team, year=year)
            PhotoPersonFactory(photo=photo, person=person)

        response = client.get(person.get_absolute_url())
        html = response.content.decode()

        entry = response.context["career_entries"][0]
        assert entry.photo_years_label == "2015"
        assert "2009 — 2010" in html
        assert "2015" in html
        assert "2009 — 2015" not in html

    def test_extra_team_from_photo_is_shown(self, client, person, baseball, user):
        """Без команды отметки в «Карьеру» идёт только основная команда."""
        primary = make_team(baseball, user, "СКВ")
        extra = make_team(baseball, user, "Грин Сокс")
        photo = PhotoFactory(team=primary, year=2010)
        photo.extra_teams.add(extra)
        PhotoPersonFactory(photo=photo, person=person)

        response = client.get(person.get_absolute_url())
        html = response.content.decode()

        assert response.status_code == 200
        teams = {entry.team for entry in response.context["career_entries"]}
        assert teams == {primary}
        assert "Грин Сокс" not in html

    def test_extra_team_of_link_is_shown(self, client, person, baseball, user):
        """Явная команда отметки даёт в «Карьеру» только её."""
        primary = make_team(baseball, user, "СКВ")
        extra = make_team(baseball, user, "Грин Сокс")
        photo = PhotoFactory(team=primary, year=2010)
        photo.extra_teams.add(extra)
        PhotoPersonFactory(photo=photo, person=person, team=extra)

        response = client.get(person.get_absolute_url())
        html = response.content.decode()

        teams = {entry.team for entry in response.context["career_entries"]}
        assert teams == {extra}
        assert "Грин Сокс" in html

    @pytest.mark.parametrize("role", ["spectator", "umpire", "photographer"])
    def test_non_playing_role_gives_no_team(self, client, person, baseball, user, role):
        """Зритель, судья и фотограф команду в «Карьеру» не дают."""
        team = make_team(baseball, user, "СКВ")
        photo = PhotoFactory(team=team, year=2010)
        PhotoPersonFactory(photo=photo, person=person, role=role)

        response = client.get(person.get_absolute_url())

        assert response.context["career_entries"] == []
        assert "Карьера" not in response.content.decode()

    def test_confirmed_team_keeps_photo_roles(self, client, person, baseball, user):
        """Роль со снимка не теряется, если команда уже в членстве."""
        team = make_team(baseball, user, "СКВ")
        TeamMembership.objects.create(
            team=team, person=person, year_from=2009, year_to=2010
        )
        photo = PhotoFactory(team=team, year=2010)
        PhotoPersonFactory(photo=photo, person=person, role="coach")

        response = client.get(person.get_absolute_url())
        entry = response.context["career_entries"][0]

        assert entry.photo_roles_label == "тренер"
        assert "тренер" in response.content.decode()

    @pytest.mark.parametrize(
        "years,expected",
        [
            ([2010], "2010"),
            ([2009, 2010], "2009 — 2010"),
            ([2009, 2015], "2009, 2015"),
            ([2009, 2010, 2015], "2009 — 2010, 2015"),
        ],
    )
    def test_photo_years_are_merged(
        self, client, person, baseball, user, years, expected
    ):
        team = make_team(baseball, user, "СКВ")
        for year in years:
            photo = PhotoFactory(team=team, year=year)
            PhotoPersonFactory(photo=photo, person=person)

        response = client.get(person.get_absolute_url())
        entry = response.context["career_entries"][0]

        assert entry.photo_years_label == expected
        assert expected in response.content.decode()

    def test_no_career_without_photos(self, client, person):
        html = client.get(person.get_absolute_url()).content.decode()

        assert "Карьера" not in html


class TestPersonPositions:
    """Позиции в шапке — уникальные непустые значения из членств."""

    def test_unique_positions_are_shown(self, client, person, baseball, user):
        team = make_team(baseball, user, "Соколы")
        other = make_team(baseball, user, "Динамо")
        TeamMembership.objects.create(
            team=team, person=person, year_from=2000, position="pitcher"
        )
        TeamMembership.objects.create(
            team=team,
            person=person,
            year_from=2001,
            role="coach",
            position="pitcher",
        )
        TeamMembership.objects.create(
            team=other, person=person, year_from=2002, position="тренер"
        )
        TeamMembership.objects.create(
            team=other, person=person, year_from=2003, position="  "
        )

        response = client.get(person.get_absolute_url())

        assert set(response.context["positions"]) == {"pitcher", "тренер"}
        assert len(response.context["positions"]) == 2
        assert "pitcher" in response.content.decode()

    def test_no_positions_without_memberships(self, client, person):
        response = client.get(person.get_absolute_url())

        assert response.context["positions"] == []

    def test_header_positions_are_not_duplicated(self, client, person, baseball, user):
        team = make_team(baseball, user, "Соколы")
        TeamMembership.objects.create(
            team=team, person=person, year_from=2000, position="pitcher"
        )
        TeamMembership.objects.create(
            team=team,
            person=person,
            year_from=2001,
            position="pitcher, 3rd base",
        )

        response = client.get(person.get_absolute_url())

        assert response.context["positions"] == ["pitcher", "3rd base"]
        html = response.content.decode()
        assert "pitcher, 3rd base" in html
        assert "pitcher, pitcher" not in html

    def test_career_row_prints_both_positions(self, client, person, baseball, user):
        team = make_team(baseball, user, "Соколы")
        TeamMembership.objects.create(
            team=team,
            person=person,
            year_from=2000,
            year_to=2002,
            position="3rd base, pitcher",
        )

        response = client.get(person.get_absolute_url())
        rows = response.context["career_entries"][0].membership_rows

        assert rows[0].position == "pitcher, 3rd base"
        assert "pitcher, 3rd base" in response.content.decode()


class TestPersonBioAndAttributes:
    def test_bio_is_shown(self, client, user):
        person = make_person(user, bio="Тренер и играющий капитан «Соколов».")

        html = client.get(person.get_absolute_url()).content.decode()

        assert "Тренер и играющий капитан" in html

    def test_known_attribute_key_is_translated(self, client, user):
        person = publish_with_attributes(make_person(user), {"stage": "финал"})

        response = client.get(person.get_absolute_url())

        assert response.context["attribute_items"] == [
            {"label": "Этап", "value": "финал"}
        ]

    def test_service_key_is_hidden(self, client, user):
        person = publish_with_attributes(
            make_person(user), {"demo": True, "stage": "финал"}
        )

        response = client.get(person.get_absolute_url())
        labels = [item["label"] for item in response.context["attribute_items"]]

        assert labels == ["Этап"]

    def test_no_attributes_section_when_empty(self, client, person):
        html = client.get(person.get_absolute_url()).content.decode()

        assert "Дополнительно" not in html

    def test_no_bio_section_when_empty(self, client, person):
        html = client.get(person.get_absolute_url()).content.decode()

        assert "Биография" not in html


class TestPersonPageLayout:
    def test_breadcrumbs_use_public_name(self, client, user):
        person = make_person(user, "Алексей", "Громов")

        html = client.get(person.get_absolute_url()).content.decode()

        assert "Главная" in html
        assert person.public_name in html

    def test_breadcrumbs_hide_last_name(self, client, user):
        person = make_person(
            user,
            "Кирилл",
            "Прохоров",
            name_visibility=NameVisibility.FIRST_NAME_ONLY,
        )

        html = client.get(person.get_absolute_url()).content.decode()

        assert "Прохоров" not in html

    def test_minimal_person_opens(self, client, user):
        person = make_person(user, "Пустой", "Человек")

        response = client.get(person.get_absolute_url())

        assert response.status_code == 200

    def test_minimal_person_has_no_empty_sections(self, client, user):
        person = make_person(user, "Пустой", "Человек")

        html = client.get(person.get_absolute_url()).content.decode()

        for heading in (
            "Биография",
            "Карьера",
            "Фотографии",
            "Также известен как",
            "Дополнительно",
        ):
            # Слово может стоять в блоке «Чего не хватает»; пустая секция —
            # это отсутствие заголовка, а не слова на странице.
            assert f">{heading}</h2>" not in html

    @pytest.mark.parametrize(
        "kwargs,expected",
        [
            ({"birth_year": 1955, "death_year": 2019}, "1955 — 2019"),
            ({"birth_year": 1958}, "род. 1958"),
            ({"death_year": 2008}, "ум. 2008"),
        ],
    )
    def test_lifespan_labels(self, client, user, kwargs, expected):
        person = make_person(user, "Юрий", "Савельев", **kwargs)

        html = client.get(person.get_absolute_url()).content.decode()

        assert expected in html

    def test_no_lifespan_without_years(self, client, user):
        person = make_person(user, "Юрий", "Савельев")

        html = client.get(person.get_absolute_url()).content.decode()

        assert "род." not in html
        assert "ум." not in html

    def test_english_locale_uses_english_labels(self, client, user):
        person = make_person(user, "Юрий", "Савельев", birth_year=1958)

        response = client.get(
            person.get_absolute_url(), headers={"accept-language": "en"}
        )
        html = response.content.decode()

        assert "born 1958" in html


class TestPersonActions:
    """Кнопки правки и вклада на публичной странице.

    Право считает представление: кнопка, которая отвечает 404, хуже
    её отсутствия. Гость не правит ничего, а вошедший посторонний
    дополняет пустые сведения опубликованного человека.
    """

    def test_guest_sees_no_edit_buttons(self, client, person):
        html = client.get(person.get_absolute_url()).content.decode()

        assert reverse("catalog:person_update", args=[person.slug]) not in html
        assert "Дополнить сведения" not in html

    def test_author_sees_edit_button(self, client, person, user):
        client.force_login(user)

        html = client.get(person.get_absolute_url()).content.decode()

        assert reverse("catalog:person_update", args=[person.slug]) in html
        assert "Редактировать" in html
        assert reverse("catalog:person_contribute", args=[person.slug]) not in html

    def test_moderator_sees_edit(self, client, person, moderator):
        client.force_login(moderator)

        html = client.get(person.get_absolute_url()).content.decode()

        assert reverse("catalog:person_update", args=[person.slug]) in html
        assert "Редактировать" in html

    def test_stranger_sees_contribute_label_on_edit_url(
        self, client, person, other_user
    ):
        client.force_login(other_user)

        html = client.get(person.get_absolute_url()).content.decode()

        assert reverse("catalog:person_update", args=[person.slug]) in html
        assert "Дополнить сведения" in html
        assert reverse("catalog:person_contribute", args=[person.slug]) not in html

    def test_trusted_sees_full_edit_on_published(self, client, person, trusted_user):
        """Доверенный правит опубликованную карточку полностью."""
        client.force_login(trusted_user)

        html = client.get(person.get_absolute_url()).content.decode()

        assert reverse("catalog:person_update", args=[person.slug]) in html

    def test_trusted_does_not_see_edit_on_draft(
        self, client, draft_person, trusted_user
    ):
        """Чужой черновик доверенному не открывается."""
        client.force_login(trusted_user)

        response = client.get(
            reverse("catalog:person_update", args=[draft_person.slug])
        )

        assert response.status_code == 404

    def test_missing_block_lists_empty_fields(self, client, person):
        html = client.get(person.get_absolute_url()).content.decode()

        assert "Чего не хватает" in html
        for label in ("Год рождения", "Команды", "Варианты имени", "Фотографии"):
            assert label in html

    def test_missing_block_skips_hidden_name_fields(self, client, user):
        """При «только имя» вкладчик не заполняет фамилию и год рождения."""
        person = make_person(
            user,
            "Кирилл",
            "Прохоров",
            name_visibility=NameVisibility.FIRST_NAME_ONLY,
        )

        html = client.get(person.get_absolute_url()).content.decode()

        assert "Чего не хватает" in html
        assert "Год рождения" not in html
        assert "Фамилия" not in html

    def test_complete_person_has_no_missing_block(self, client, person, user, baseball):
        person.birth_year = 1970
        person.save()
        TeamMembership.objects.create(
            team=make_team(baseball, user),
            person=person,
        )
        PersonName.objects.create(
            person=person, value="Иван Смирнов", kind=NameKind.ALT_SPELLING
        )
        photo = PhotoFactory()
        photo.photo_persons.create(person=person)

        html = client.get(person.get_absolute_url()).content.decode()

        assert "Чего не хватает" not in html


class TestIsFullNamePublic:
    @pytest.mark.parametrize(
        "visibility,expected",
        [
            (NameVisibility.FULL, True),
            (NameVisibility.FIRST_NAME_ONLY, False),
            (NameVisibility.HIDDEN, False),
        ],
    )
    def test_matches_name_visibility(self, visibility, expected):
        person = Person(
            first_name="Иван", last_name="Смирнов", name_visibility=visibility
        )

        assert person.is_full_name_public is expected


class TestPersonClaimOnPage:
    """Кнопка «Это я», страница подтверждения и метка владельца."""

    def test_guest_sees_no_claim_button(self, client, person):
        html = client.get(person.get_absolute_url()).content.decode()

        assert reverse("catalog:person_claim", args=[person.slug]) not in html

    def test_user_sees_claim_link_on_free_card(self, client, person, other_user):
        client.force_login(other_user)

        html = client.get(person.get_absolute_url()).content.decode()

        assert reverse("catalog:person_claim", args=[person.slug]) in html
        assert "Заявку проверит модератор" in html

    def test_confirmation_page_shows_explanation_and_form(
        self, client, person, other_user
    ):
        client.force_login(other_user)

        response = client.get(reverse("catalog:person_claim", args=[person.slug]))

        html = response.content.decode()
        assert response.status_code == 200
        assert "Модератор проверит её" in html
        assert person.public_name in html
        assert 'name="message"' in html
        assert "Отправить заявку" in html

    def test_confirmation_page_shows_initials_without_last_name(
        self, client, user, other_user
    ):
        person = make_person(
            user,
            "Кирилл",
            "Прохоров",
            name_visibility=NameVisibility.FIRST_NAME_ONLY,
        )
        client.force_login(other_user)

        html = client.get(
            reverse("catalog:person_claim", args=[person.slug])
        ).content.decode()

        assert "person-avatar--initials" in html
        assert ">КП<" in html
        assert "Прохоров" not in html

    def test_post_creates_claim_with_message_and_redirects_back(
        self, client, person, other_user
    ):
        client.force_login(other_user)
        url = reverse("catalog:person_claim", args=[person.slug])

        response = client.post(
            url,
            {
                "message": "Играл в команде в 1990-е.",
                "next": person.get_absolute_url(),
            },
            follow=True,
        )

        claim = PersonClaim.objects.get(user=other_user, person=person)
        assert claim.status == PersonClaimStatus.NEW
        assert claim.message == "Играл в команде в 1990-е."
        assert response.redirect_chain[-1][0] == person.get_absolute_url()
        assert "Заявка на рассмотрении" in response.content.decode()

    def test_pending_claim_redirects_from_confirmation_page(
        self, client, person, other_user
    ):
        PersonClaimFactory(user=other_user, person=person)
        client.force_login(other_user)

        response = client.get(
            reverse("catalog:person_claim", args=[person.slug]), follow=True
        )

        assert response.redirect_chain[-1][0] == person.get_absolute_url()
        assert "Заявка уже на рассмотрении." in response.content.decode()

    def test_repeated_post_does_not_create_second_claim(
        self, client, person, other_user
    ):
        client.force_login(other_user)
        url = reverse("catalog:person_claim", args=[person.slug])

        client.post(url, {"message": "Первый раз."})
        response = client.post(url, {"message": "Второй раз."}, follow=True)

        assert PersonClaim.objects.filter(user=other_user, person=person).count() == 1
        assert "Заявка уже на рассмотрении" in response.content.decode()

    def test_post_without_message_is_400(self, client, person, other_user):
        client.force_login(other_user)

        response = client.post(
            reverse("catalog:person_claim", args=[person.slug]),
            {"message": "   "},
        )

        assert response.status_code == 400
        assert not PersonClaim.objects.exists()

    def test_occupied_card_redirects_without_creating_claim(
        self, client, person, user, other_user
    ):
        person.is_claimed = True
        person.save(update_fields=["is_claimed", "updated_at"])
        user.person = person
        user.save(update_fields=["person"])
        client.force_login(other_user)

        response = client.post(
            reverse("catalog:person_claim", args=[person.slug]),
            {"message": "Это я."},
            follow=True,
        )

        assert response.redirect_chain[-1][0] == person.get_absolute_url()
        assert "Эту карточку сейчас нельзя заявить." in response.content.decode()
        assert not PersonClaim.objects.exists()

    def test_pending_claim_shows_status_without_button(
        self, client, person, other_user
    ):
        PersonClaimFactory(user=other_user, person=person)
        client.force_login(other_user)

        html = client.get(person.get_absolute_url()).content.decode()

        assert "Заявка на рассмотрении" in html
        assert reverse("catalog:person_claim", args=[person.slug]) not in html

    def test_rejected_claim_shows_reason_and_allows_new_claim(
        self, client, person, other_user
    ):
        PersonClaimFactory(
            user=other_user,
            person=person,
            status=PersonClaimStatus.REJECTED,
            reason="Это не вы",
        )
        client.force_login(other_user)

        page = client.get(person.get_absolute_url()).content.decode()
        assert "Заявка отклонена" in page
        assert "Это не вы" in page
        assert reverse("catalog:person_claim", args=[person.slug]) in page

        url = reverse("catalog:person_claim", args=[person.slug])
        html = client.get(url).content.decode()
        assert "Прошлая заявка отклонена: Это не вы" in html

        response = client.post(
            url, {"message": "Это я, теперь с подробностями."}, follow=True
        )
        assert response.redirect_chain[-1][0] == person.get_absolute_url()
        assert PersonClaim.objects.filter(
            user=other_user, person=person, status=PersonClaimStatus.NEW
        ).exists()

    def test_owner_card_hides_button_and_shows_public_label(
        self, client, person, user, other_user
    ):
        person.is_claimed = True
        person.save(update_fields=["is_claimed", "updated_at"])
        user.person = person
        user.save(update_fields=["person"])
        client.force_login(other_user)

        html = client.get(person.get_absolute_url()).content.decode()

        assert reverse("catalog:person_claim", args=[person.slug]) not in html
        assert "Карточку ведёт сам человек" in html
        assert "Это я — подтверждено модератором" not in html

    def test_owner_sees_confirmed_label(self, client, person, user):
        person.is_claimed = True
        person.save(update_fields=["is_claimed", "updated_at"])
        user.person = person
        user.save(update_fields=["person"])
        client.force_login(user)

        html = client.get(person.get_absolute_url()).content.decode()

        assert "Это я — подтверждено модератором" in html
        assert "Карточку ведёт сам человек" not in html

    def test_user_with_another_card_sees_no_button(self, client, person, other_user):
        own = make_person(other_user, "Пётр", "Иванов")
        other_user.person = own
        other_user.save(update_fields=["person"])
        client.force_login(other_user)

        html = client.get(person.get_absolute_url()).content.decode()

        assert reverse("catalog:person_claim", args=[person.slug]) not in html

    def test_draft_is_404_for_stranger(self, client, draft_person, other_user):
        client.force_login(other_user)
        url = reverse("catalog:person_claim", args=[draft_person.slug])

        assert client.get(url).status_code == 404
        assert client.post(url, {"message": "Это я."}).status_code == 404
        assert not PersonClaim.objects.exists()

    def test_draft_author_sees_claim_link(self, client, draft_person, user):
        client.force_login(user)

        html = client.get(draft_person.get_absolute_url()).content.decode()

        assert reverse("catalog:person_claim", args=[draft_person.slug]) in html

    def test_draft_confirmation_page_shows_draft_notice(
        self, client, draft_person, user
    ):
        client.force_login(user)

        response = client.get(reverse("catalog:person_claim", args=[draft_person.slug]))

        html = response.content.decode()
        assert response.status_code == 200
        assert "Карточка ещё не опубликована" in html
        assert 'name="message"' in html
        assert "Отправить заявку" in html

    def test_draft_post_creates_claim(self, client, draft_person, user):
        client.force_login(user)
        url = reverse("catalog:person_claim", args=[draft_person.slug])

        response = client.post(
            url,
            {
                "message": "Это я на этом фото.",
                "next": draft_person.get_absolute_url(),
            },
            follow=True,
        )

        claim = PersonClaim.objects.get(user=user, person=draft_person)
        assert claim.status == PersonClaimStatus.NEW
        assert response.redirect_chain[-1][0] == draft_person.get_absolute_url()
        assert "Заявка на рассмотрении" in response.content.decode()

    def test_anonymous_get_redirects_to_login_with_next(self, client, person):
        url = reverse("catalog:person_claim", args=[person.slug])

        response = client.get(url)

        assert response.status_code == 302
        assert response.url.startswith(reverse("account_login"))
        query = parse_qs(urlsplit(response.url).query)
        assert query["next"] == [url]

    def test_anonymous_post_redirects_to_login_with_next(self, client, person):
        response = client.post(reverse("catalog:person_claim", args=[person.slug]))

        assert response.status_code == 302
        assert response.url.startswith(reverse("account_login"))

    def test_next_rejects_foreign_host(self, client, person, other_user):
        client.force_login(other_user)

        response = client.post(
            reverse("catalog:person_claim", args=[person.slug]),
            {"message": "Это я.", "next": "https://evil.example/"},
        )

        assert response.url == person.get_absolute_url()


class TestPersonAuthorLink:
    """Ссылка на аккаунт автора — только модератору."""

    def test_moderator_sees_author_account_link(self, client, person, moderator):
        client.force_login(moderator)

        html = client.get(person.get_absolute_url()).content.decode()

        assert reverse("moderation:user_detail", args=[person.created_by.pk]) in html

    def test_guest_does_not_see_author_account_link(self, client, person):
        html = client.get(person.get_absolute_url()).content.decode()

        assert "/moderation/users/" not in html

    def test_author_does_not_see_author_account_link(self, client, person, user):
        client.force_login(user)

        html = client.get(person.get_absolute_url()).content.decode()

        assert "/moderation/users/" not in html

    def test_anonymized_author_has_no_link(self, client, person, moderator):
        person.created_by.anonymized_at = timezone.now()
        person.created_by.save(update_fields=["anonymized_at"])
        client.force_login(moderator)

        html = client.get(person.get_absolute_url()).content.decode()

        assert "/moderation/users/" not in html
