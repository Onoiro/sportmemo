"""Несколько команд на фото: свойства модели и правила связей.

Основная команда живёт в `Photo.team`, дополнительные — в `PhotoTeam`.
Порядок и подписи собирает модель, чтобы шаблон печатал готовое.
Добавление, снятие, смена основной и слияние живут в
`apps/photos/teams.py`: одна точка правила на форму, представление
и слияние дубликатов.
"""

import pytest

from apps.core.models import Status
from apps.photos import teams
from apps.photos.forms import PhotoContributeForm, PhotoDetailsForm, PhotoTeamForm
from apps.photos.models import PhotoPerson, PhotoTeam
from apps.photos.services import can_add_team, can_change_teams, can_edit_photo
from tests.factories import (
    EventFactory,
    ModeratorFactory,
    PersonFactory,
    PhotoFactory,
    PhotoPersonFactory,
    TeamFactory,
    UserFactory,
)

pytestmark = pytest.mark.django_db


def _errors_text(form, field):
    """Текст ошибок поля: тесты ищут в нём причину отказа."""
    return " ".join(form.errors.get(field, []))


def test_teams_empty():
    """Без команд свойства отдают пустые значения, а не падают."""
    photo = PhotoFactory()

    assert photo.teams == ()
    assert photo.teams_summary == ""
    assert photo.teams_heading == "Команда"
    assert photo.extra_team_names == []


def test_teams_primary_only():
    """Одна основная команда — она же подпись карточки."""
    team = TeamFactory(name="Соколы")
    photo = PhotoFactory(team=team)

    assert photo.teams == (team,)
    assert photo.teams_summary == "Соколы"
    assert photo.teams_heading == "Команда"
    assert photo.extra_team_names == []


def test_teams_primary_first_and_extra_sorted():
    """Основная первая, дополнительные по алфавиту, а не по порядку."""
    primary = TeamFactory(name="Ястребы")
    late = TeamFactory(name="Барсы")
    early = TeamFactory(name="Акулы")
    photo = PhotoFactory(team=primary)
    PhotoTeam.objects.create(photo=photo, team=late)
    PhotoTeam.objects.create(photo=photo, team=early)

    assert photo.teams == (primary, early, late)
    assert photo.extra_team_names == ["Акулы", "Барсы"]
    assert photo.teams_summary == "Ястребы, ещё 2"
    assert photo.teams_heading == "Команды"


def test_teams_summary_for_four_teams():
    """Предел лимита: основная и три дополнительных."""
    primary = TeamFactory(name="Ястребы")
    photo = PhotoFactory(team=primary)
    for name in ("Акулы", "Барсы", "Волки"):
        PhotoTeam.objects.create(photo=photo, team=TeamFactory(name=name))

    assert len(photo.teams) == 4
    assert photo.teams_summary == "Ястребы, ещё 3"


def test_primary_team_is_not_duplicated():
    """Битые данные: основная ещё и в связях — показывается один раз."""
    team = TeamFactory(name="Соколы")
    photo = PhotoFactory(team=team)
    PhotoTeam.objects.create(photo=photo, team=team)

    assert photo.teams == (team,)
    assert photo.teams_summary == "Соколы"
    assert photo.extra_team_names == []


def test_extra_teams_without_primary():
    """Битые данные: основная очищена, дополнительные остались."""
    photo = PhotoFactory()
    team = TeamFactory(name="Соколы")
    PhotoTeam.objects.create(photo=photo, team=team)

    assert photo.teams == (team,)
    assert photo.teams_summary == "Соколы"
    assert photo.extra_team_names == ["Соколы"]


def test_add_team_remembers_author():
    """Связь помнит, кто её добавил: это нужно лимиту вклада."""
    photo = PhotoFactory()
    team = TeamFactory()
    user = UserFactory()

    link = teams.add_team(photo, team, user)

    assert link.photo_id == photo.pk
    assert link.team_id == team.pk
    assert link.added_by == user


def test_add_team_ignores_primary_and_duplicates():
    """Основную не добавляем, повторный клик не создаёт вторую связь."""
    primary = TeamFactory()
    photo = PhotoFactory(team=primary)
    extra = TeamFactory()

    assert teams.add_team(photo, primary, None) is None
    assert teams.add_team(photo, extra, None) is not None
    assert teams.add_team(photo, extra, None) is None
    assert photo.photo_teams.count() == 1


def test_add_team_stops_at_limit():
    """Четыре команды — предел: пятая не добавляется."""
    photo = PhotoFactory(team=TeamFactory())
    for _ in range(3):
        assert teams.add_team(photo, TeamFactory(), None) is not None

    assert teams.teams_limit_reached(photo)
    assert teams.add_team(photo, TeamFactory(), None) is None
    assert photo.photo_teams.count() == 3


def test_remove_team_removes_extra_only():
    """Основную снять нельзя, дополнительную — можно."""
    primary = TeamFactory()
    photo = PhotoFactory(team=primary)
    link = teams.add_team(photo, TeamFactory(), None)

    assert teams.remove_team(photo, link) is True
    assert not photo.photo_teams.exists()

    broken = PhotoTeam.objects.create(photo=photo, team=primary)
    assert teams.remove_team(photo, broken) is False
    assert PhotoTeam.objects.filter(pk=broken.pk).exists()


def test_set_primary_moves_old_team_to_extra():
    """Старая основная не теряется, новая уходит из связей."""
    primary = TeamFactory(name="Ястребы")
    photo = PhotoFactory(team=primary)
    extra = TeamFactory(name="Акулы")
    teams.add_team(photo, extra, None)

    assert teams.set_primary_team(photo, extra, None) is True

    photo.refresh_from_db()
    assert photo.team_id == extra.pk
    assert list(photo.extra_teams.values_list("pk", flat=True)) == [primary.pk]
    assert len(photo.teams) == 2


def test_set_primary_ignores_unknown_team():
    """Кнопка применяется к строке списка, а не к новой команде."""
    photo = PhotoFactory(team=TeamFactory())

    assert teams.set_primary_team(photo, TeamFactory(), None) is False
    assert teams.set_primary_team(photo, photo.team, None) is False


def test_replace_primary_keeps_old_team():
    """Смена основной в полной форме сохраняет старую в дополнительных."""
    old = TeamFactory()
    photo = PhotoFactory(team=old)
    new = TeamFactory()
    photo.team = new
    photo.save()

    teams.replace_primary(photo, old, new, None)

    assert set(photo.extra_teams.values_list("pk", flat=True)) == {old.pk}


def test_replace_primary_rejects_empty_with_extra():
    """Дополнительные без основной запрещены и при прямой очистке."""
    photo = PhotoFactory(team=TeamFactory())
    teams.add_team(photo, TeamFactory(), None)

    with pytest.raises(ValueError):
        teams.replace_primary(photo, photo.team, None, None)


def test_merge_photo_teams_moves_and_dedups():
    """Слияние переносит связи и не оставляет дублей."""
    source = PhotoFactory()
    target = PhotoFactory()
    shared = TeamFactory()
    only = TeamFactory()
    PhotoTeam.objects.create(photo=source, team=shared)
    PhotoTeam.objects.create(photo=source, team=only)
    PhotoTeam.objects.create(photo=target, team=shared)

    teams.merge_photo_teams(source, target)

    assert set(target.extra_teams.values_list("pk", flat=True)) == {
        shared.pk,
        only.pk,
    }
    assert not source.photo_teams.exists()


def test_merge_photo_teams_keeps_source_primary_as_extra():
    """Две основные при слиянии: вторая становится дополнительной."""
    source_primary = TeamFactory()
    target_primary = TeamFactory()
    source = PhotoFactory(team=source_primary)
    target = PhotoFactory(team=target_primary)

    teams.merge_photo_teams(source, target)

    assert set(target.extra_teams.values_list("pk", flat=True)) == {source_primary.pk}


def test_merge_photo_teams_leaves_empty_target_primary_alone():
    """Основная источника станет основной канона, а не дополнительной."""
    source = PhotoFactory(team=TeamFactory())
    target = PhotoFactory()

    teams.merge_photo_teams(source, target)

    assert not target.extra_teams.exists()


def test_merge_team_links_moves_and_cleans():
    """Слияние команд переносит связи и чистит дубли основной."""
    source_team = TeamFactory()
    target_team = TeamFactory()
    first = PhotoFactory()
    second = PhotoFactory()
    PhotoTeam.objects.create(photo=first, team=source_team)
    PhotoTeam.objects.create(photo=second, team=source_team)
    PhotoTeam.objects.create(photo=second, team=target_team)

    teams.merge_team_links(source_team, target_team)

    assert set(
        PhotoTeam.objects.filter(team=target_team).values_list("photo_id", flat=True)
    ) == {first.pk, second.pk}
    assert not PhotoTeam.objects.filter(team=source_team).exists()

    # Повторный вызов ничего не ломает.
    teams.merge_team_links(source_team, target_team)
    assert PhotoTeam.objects.filter(team=target_team).count() == 2


def test_merge_team_links_drops_extra_of_new_primary():
    """Фото, где команда стала основной, не держит её в дополнительных."""
    source_team = TeamFactory()
    target_team = TeamFactory()
    photo = PhotoFactory(team=target_team)
    PhotoTeam.objects.create(photo=photo, team=target_team)

    teams.merge_team_links(source_team, target_team)

    assert not PhotoTeam.objects.filter(photo=photo).exists()


def _assert_links_consistent(photo):
    """Инвариант: команда отметки — NULL или одна из команд фото."""
    allowed = {team.pk for team in photo.teams}
    for link in PhotoPerson.objects.filter(photo=photo):
        assert link.team_id is None or link.team_id in allowed
        assert link.team_id != photo.team_id


def test_remove_team_moves_links_to_primary():
    """Снятая дополнительная команда не остаётся у отметок."""
    primary = TeamFactory()
    extra = TeamFactory()
    photo = PhotoFactory(team=primary)
    link = teams.add_team(photo, extra, None)
    marked = PhotoPersonFactory(photo=photo, team=extra)
    untouched = PhotoPersonFactory(photo=photo)

    assert teams.remove_team(photo, link) is True

    marked.refresh_from_db()
    untouched.refresh_from_db()
    assert marked.team_id is None
    assert untouched.team_id is None
    _assert_links_consistent(photo)


def test_set_primary_pins_old_primary_links():
    """`NULL`-отметки остаются в прежней основной, отметки новой — `NULL`."""
    primary = TeamFactory()
    extra = TeamFactory()
    photo = PhotoFactory(team=primary)
    teams.add_team(photo, extra, None)
    old_link = PhotoPersonFactory(photo=photo)
    extra_link = PhotoPersonFactory(photo=photo, team=extra)

    assert teams.set_primary_team(photo, extra, None) is True

    old_link.refresh_from_db()
    extra_link.refresh_from_db()
    assert old_link.team_id == primary.pk
    assert extra_link.team_id is None
    _assert_links_consistent(photo)


def test_replace_primary_pins_old_primary_links():
    """Смена основной в полной форме нормализует отметки тем же правилом."""
    old = TeamFactory()
    new = TeamFactory()
    photo = PhotoFactory(team=old)
    PhotoTeam.objects.create(photo=photo, team=new)
    old_link = PhotoPersonFactory(photo=photo)
    new_link = PhotoPersonFactory(photo=photo, team=new)

    photo.team = new
    photo.save()
    teams.replace_primary(photo, old, new, None)

    old_link.refresh_from_db()
    new_link.refresh_from_db()
    assert old_link.team_id == old.pk
    assert new_link.team_id is None
    _assert_links_consistent(photo)


def test_merge_team_links_moves_person_teams():
    """Слияние команд переводит отметки `source → target`."""
    source_team = TeamFactory()
    target_team = TeamFactory()
    photo = PhotoFactory(team=TeamFactory())
    PhotoTeam.objects.create(photo=photo, team=source_team)
    PhotoTeam.objects.create(photo=photo, team=target_team)
    link = PhotoPersonFactory(photo=photo, team=source_team)

    teams.merge_team_links(source_team, target_team)

    link.refresh_from_db()
    assert link.team_id == target_team.pk
    _assert_links_consistent(photo)


def test_merge_team_links_clears_team_of_new_primary():
    """Если `target` стала основной фото, отметка становится `NULL`."""
    source_team = TeamFactory()
    target_team = TeamFactory()
    photo = PhotoFactory(team=source_team)
    PhotoTeam.objects.create(photo=photo, team=target_team)
    link = PhotoPersonFactory(photo=photo, team=target_team)

    # `Team._merge_relations()` переносит основную команду фото на target.
    photo.team = target_team
    photo.save()
    teams.merge_team_links(source_team, target_team)

    link.refresh_from_db()
    assert link.team_id is None
    _assert_links_consistent(photo)


def test_resolve_team_finds_published_team():
    """Резолв находит опубликованную команду по названию."""
    team = TeamFactory(name="Соколы", status=Status.PUBLISHED)
    photo = PhotoFactory()

    assert teams.resolve_team(photo, None, "Соколы") == team


def test_resolve_team_hides_foreign_draft():
    """Чужой черновик в резолв не попадает, как и в форму загрузки."""
    TeamFactory(name="Соколы", status=Status.DRAFT)
    photo = PhotoFactory()

    assert teams.resolve_team(photo, None, "Соколы") is None


class TestCanAddTeam:
    """Добавление команды повторяет правило дополнения сведений."""

    def test_anonymous_cannot_add(self, baseball):
        photo = PhotoFactory(sport=baseball, status=Status.PUBLISHED)

        assert can_add_team(None, photo) is False

    def test_regular_user_adds_on_published_photo(self, baseball):
        photo = PhotoFactory(sport=baseball, status=Status.PUBLISHED)

        assert can_add_team(UserFactory(), photo) is True

    def test_regular_user_cannot_add_on_foreign_draft(self, baseball):
        photo = PhotoFactory(sport=baseball, status=Status.DRAFT)

        assert can_add_team(UserFactory(), photo) is False

    def test_author_adds_on_own_draft(self, user, baseball):
        photo = PhotoFactory(uploaded_by=user, sport=baseball, status=Status.DRAFT)

        assert can_add_team(user, photo) is True

    def test_moderator_of_another_sport_cannot_add_on_draft(self, baseball, softball):
        photo = PhotoFactory(sport=softball, status=Status.DRAFT)

        assert (
            can_add_team(ModeratorFactory(moderated_sports=[baseball]), photo) is False
        )


class TestCanChangeTeams:
    """Снятие и смена основной — узкое право, а не полная правка.

    Доверенный автор исправляет ошибку на опубликованном фото, но чужую
    форму метаданных не получает: `can_edit_photo` для него остаётся False.
    """

    def test_anonymous_cannot_change(self, baseball):
        photo = PhotoFactory(sport=baseball, status=Status.PUBLISHED)

        assert can_change_teams(None, photo) is False

    def test_author_can_change(self, user, baseball):
        photo = PhotoFactory(uploaded_by=user, sport=baseball)

        assert can_change_teams(user, photo) is True

    def test_moderator_of_same_sport_can_change(self, baseball):
        photo = PhotoFactory(sport=baseball)

        assert (
            can_change_teams(ModeratorFactory(moderated_sports=[baseball]), photo)
            is True
        )

    def test_moderator_of_another_sport_cannot_change(self, baseball, softball):
        photo = PhotoFactory(sport=softball)

        moderator = ModeratorFactory(moderated_sports=[baseball])
        assert can_change_teams(moderator, photo) is False

    def test_trusted_can_change_on_published_photo(self, baseball):
        photo = PhotoFactory(sport=baseball, status=Status.PUBLISHED)
        trusted = UserFactory(is_trusted=True)

        assert can_change_teams(trusted, photo) is True
        # Полной правки чужого фото доверенный не получает.
        assert can_edit_photo(trusted, photo) is False

    def test_trusted_cannot_change_on_foreign_draft(self, baseball):
        photo = PhotoFactory(sport=baseball, status=Status.DRAFT)

        assert can_change_teams(UserFactory(is_trusted=True), photo) is False

    def test_regular_user_cannot_change(self, baseball):
        photo = PhotoFactory(sport=baseball, status=Status.PUBLISHED)

        assert can_change_teams(UserFactory(), photo) is False


class TestPhotoTeamForm:
    """Добавление команды блоком: резолв названия и подсказки."""

    def test_finds_team_by_full_name(self, baseball):
        team = TeamFactory(sport=baseball, name="Соколы", city="Тула")
        team.status = Status.PUBLISHED
        team.save()
        photo = PhotoFactory(sport=baseball)

        form = PhotoTeamForm({"team_name": team.full_name}, photo=photo)

        assert form.is_valid(), form.errors
        assert form.cleaned_data["team"] == team

    def test_ambiguous_name_is_not_guessed(self, baseball):
        """Два «Соколы» в разных городах: выбор оставляет человек."""
        for city in ("Тула", "Москва"):
            team = TeamFactory(sport=baseball, name="Соколы", city=city)
            team.status = Status.PUBLISHED
            team.save()
        photo = PhotoFactory(sport=baseball)

        form = PhotoTeamForm({"team_name": "Соколы"}, photo=photo)

        assert not form.is_valid()
        assert len(form.ambiguous) == 2
        assert "Уточните" in _errors_text(form, "team_name")

    def test_unknown_name_offers_creation(self, baseball):
        photo = PhotoFactory(sport=baseball)

        form = PhotoTeamForm({"team_name": "Неизвестные"}, photo=photo)

        assert not form.is_valid()
        assert form.unresolved == "Неизвестные"
        assert form.ambiguous == []

    def test_suggestions_match_resolve(self, baseball):
        """Подсказка и резолв строятся из одной выборки."""
        team = TeamFactory(sport=baseball, name="Соколы", city="Тула")
        team.status = Status.PUBLISHED
        team.save()
        photo = PhotoFactory(sport=baseball)

        form = PhotoTeamForm(photo=photo)

        assert team.full_name in form.suggestions


class TestDetailsFormTeams:
    """Полная правка: основная команда и правило «нельзя без основной»."""

    def test_change_primary_keeps_old_team_as_extra(self, user, baseball):
        old = TeamFactory(sport=baseball)
        old.status = Status.PUBLISHED
        old.save()
        new = TeamFactory(sport=baseball)
        new.status = Status.PUBLISHED
        new.save()
        photo = PhotoFactory(sport=baseball, team=old, uploaded_by=user)

        form = PhotoDetailsForm({"team_name": new.full_name}, instance=photo, user=user)
        assert form.is_valid(), form.errors
        form.save()

        photo.refresh_from_db()
        assert photo.team == new
        assert list(photo.extra_teams.all()) == [old]

    def test_clearing_primary_with_extra_is_error(self, user, baseball):
        primary = TeamFactory(sport=baseball)
        primary.status = Status.PUBLISHED
        primary.save()
        photo = PhotoFactory(sport=baseball, team=primary, uploaded_by=user)
        PhotoTeam.objects.create(photo=photo, team=TeamFactory(sport=baseball))

        form = PhotoDetailsForm({"team_name": ""}, instance=photo, user=user)

        assert not form.is_valid()
        assert "Укажите основную команду" in _errors_text(form, "team_name")

    def test_clearing_primary_without_extra_is_allowed(self, user, baseball):
        primary = TeamFactory(sport=baseball)
        photo = PhotoFactory(sport=baseball, team=primary, uploaded_by=user)

        form = PhotoDetailsForm({"team_name": ""}, instance=photo, user=user)

        assert form.is_valid(), form.errors
        form.save()
        photo.refresh_from_db()
        assert photo.team is None

    def test_contribute_form_hides_filled_team(self, user, baseball):
        """Поле заполнено — формы нет, и правило основной не срабатывает."""
        primary = TeamFactory(sport=baseball)
        photo = PhotoFactory(sport=baseball, team=primary)
        PhotoTeam.objects.create(photo=photo, team=TeamFactory(sport=baseball))

        form = PhotoContributeForm({"caption": "Финал"}, instance=photo, user=user)

        assert form.is_valid(), form.errors
        assert "team_name" not in form.fields


ADD_URL = "/photos/{pk}/teams/add/"
REMOVE_URL = "/photos/{pk}/teams/{link}/remove/"
PRIMARY_URL = "/photos/{pk}/teams/{link}/primary/"
LOGIN_URL = "/accounts/login/"


def _url(template, photo, link=None):
    return template.format(pk=photo.pk, link=getattr(link, "pk", None))


def _published_team(**kwargs):
    return TeamFactory(status=Status.PUBLISHED, **kwargs)


class TestTeamViews:
    """Действия с командами: права, ответы формы и сообщения."""

    def test_get_is_not_allowed(self, client, user, baseball):
        """Команда — действие, а не страница: GET отвечает 405."""
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        client.force_login(user)

        assert client.get(_url(ADD_URL, photo)).status_code == 405

    def test_anonymous_add_goes_to_login(self, client, baseball):
        photo = PhotoFactory(sport=baseball)
        edit_url = f"/photos/{photo.pk}/edit/"

        response = client.post(
            _url(ADD_URL, photo), {"team_name": "Соколы", "next": edit_url}
        )

        assert response.status_code == 302
        assert response["Location"] == f"{LOGIN_URL}?next={edit_url}"

    def test_author_adds_team_on_draft(self, client, user, baseball):
        team = _published_team(sport=baseball, name="Соколы", city="Тула")
        photo = PhotoFactory(uploaded_by=user, sport=baseball, status=Status.DRAFT)
        client.force_login(user)

        response = client.post(
            _url(ADD_URL, photo),
            {"team_name": team.full_name, "next": f"/photos/{photo.pk}/edit/"},
        )

        assert response.status_code == 302
        link = PhotoTeam.objects.get(photo=photo, team=team)
        assert link.added_by == user

    def test_contributor_adds_team_to_foreign_published_photo(
        self, client, user, other_user, baseball
    ):
        """Вторая команда чаще известна другому человеку, а не автору."""
        team = _published_team(sport=baseball, name="Соколы", city="Тула")
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        client.force_login(other_user)

        response = client.post(_url(ADD_URL, photo), {"team_name": team.full_name})

        assert response.status_code == 302
        link = PhotoTeam.objects.get(photo=photo, team=team)
        assert link.added_by == other_user

    def test_contributor_cannot_add_to_foreign_draft(
        self, client, user, other_user, baseball
    ):
        """Чужой черновик — 404, а не 403: не раскрываем его существование."""
        team = _published_team(sport=baseball, name="Соколы", city="Тула")
        photo = PhotoFactory(uploaded_by=user, sport=baseball, status=Status.DRAFT)
        client.force_login(other_user)

        response = client.post(_url(ADD_URL, photo), {"team_name": team.full_name})

        assert response.status_code == 404
        assert not PhotoTeam.objects.filter(photo=photo).exists()

    def test_unknown_name_returns_page_with_error(self, client, user, baseball):
        """Невалидный POST отвечает 400: человек видит, что не так."""
        photo = PhotoFactory(uploaded_by=user, sport=baseball, status=Status.DRAFT)
        client.force_login(user)

        response = client.post(_url(ADD_URL, photo), {"team_name": "Неизвестные"})

        assert response.status_code == 400
        assert "team_name" in response.context["teams_form"].errors
        assert not PhotoTeam.objects.filter(photo=photo).exists()

    def test_repeated_add_says_already_listed(self, client, user, baseball):
        """Двойной клик не даёт вторую связь и не молчит."""
        team = _published_team(sport=baseball, name="Соколы", city="Тула")
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        PhotoTeam.objects.create(photo=photo, team=team)
        client.force_login(user)

        response = client.post(
            _url(ADD_URL, photo), {"team_name": team.full_name}, follow=True
        )

        assert "уже указана" in response.content.decode()
        assert PhotoTeam.objects.filter(photo=photo, team=team).count() == 1

    def test_primary_team_is_not_added_as_extra(self, client, user, baseball):
        """Основная уже стоит: повтор не создаёт связь и говорит об этом."""
        primary = _published_team(sport=baseball, name="Соколы", city="Тула")
        photo = PhotoFactory(uploaded_by=user, sport=baseball, team=primary)
        client.force_login(user)

        response = client.post(
            _url(ADD_URL, photo), {"team_name": primary.full_name}, follow=True
        )

        assert "уже указана" in response.content.decode()
        assert not photo.photo_teams.exists()

    def test_limit_reports_message(self, client, user, baseball):
        """Четыре команды — предел: пятая не добавляется, причина названа."""
        photo = PhotoFactory(
            uploaded_by=user, sport=baseball, team=TeamFactory(sport=baseball)
        )
        for _ in range(3):
            PhotoTeam.objects.create(photo=photo, team=TeamFactory(sport=baseball))
        team = _published_team(sport=baseball, name="Пятые")
        client.force_login(user)

        response = client.post(
            _url(ADD_URL, photo), {"team_name": team.full_name}, follow=True
        )

        assert "не больше 4 команд" in response.content.decode()
        assert photo.photo_teams.count() == 3

    def test_author_removes_extra_team(self, client, user, baseball):
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        link = PhotoTeam.objects.create(photo=photo, team=TeamFactory(sport=baseball))
        client.force_login(user)

        response = client.post(
            _url(REMOVE_URL, photo, link), {"next": f"/photos/{photo.pk}/edit/"}
        )

        assert response.status_code == 302
        assert not PhotoTeam.objects.filter(pk=link.pk).exists()

    def test_regular_user_cannot_remove_team(self, client, user, other_user, baseball):
        """Снятие — узкое право: обычный вошедший его не получает."""
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        link = PhotoTeam.objects.create(photo=photo, team=TeamFactory(sport=baseball))
        client.force_login(other_user)

        response = client.post(_url(REMOVE_URL, photo, link))

        assert response.status_code == 404
        assert PhotoTeam.objects.filter(pk=link.pk).exists()

    def test_primary_team_cannot_be_removed(self, client, user, baseball):
        """Основную меняют, а не убирают: без неё фото потеряло бы альбом."""
        primary = TeamFactory(sport=baseball)
        photo = PhotoFactory(uploaded_by=user, sport=baseball, team=primary)
        broken = PhotoTeam.objects.create(photo=photo, team=primary)
        client.force_login(user)

        response = client.post(_url(REMOVE_URL, photo, broken), follow=True)

        assert "меняют, а не убирают" in response.content.decode()
        assert PhotoTeam.objects.filter(pk=broken.pk).exists()

    def test_trusted_makes_team_primary_on_published_photo(
        self, client, user, baseball
    ):
        """Доверенный исправляет привязку, не получая полной правки."""
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        extra = TeamFactory(sport=baseball)
        link = PhotoTeam.objects.create(photo=photo, team=extra)
        client.force_login(UserFactory(is_trusted=True))

        response = client.post(_url(PRIMARY_URL, photo, link))

        assert response.status_code == 302
        photo.refresh_from_db()
        assert photo.team_id == extra.pk

    def test_regular_user_cannot_change_primary(
        self, client, user, other_user, baseball
    ):
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        extra = TeamFactory(sport=baseball)
        link = PhotoTeam.objects.create(photo=photo, team=extra)
        client.force_login(other_user)

        response = client.post(_url(PRIMARY_URL, photo, link))

        assert response.status_code == 404
        photo.refresh_from_db()
        assert photo.team_id != extra.pk

    def test_photo_detail_offers_contribute_for_teams(self, client, user, baseball):
        """Полное фото без пустых полей: ссылка нужна ради второй команды."""
        photo = PhotoFactory(
            uploaded_by=user,
            sport=baseball,
            team=TeamFactory(sport=baseball),
            event=EventFactory(sport=baseball),
            year=1994,
            caption="Финал",
            source_origin="personal",
        )
        PhotoPerson.objects.create(
            photo=photo, person=PersonFactory(status=Status.PUBLISHED)
        )
        client.force_login(UserFactory())

        response = client.get(f"/photos/{photo.pk}/")

        assert response.status_code == 200
        assert response.context["missing"] == []
        assert response.context["can_add_teams"] is True
        assert response.context["can_contribute"] is True

    def test_photo_detail_hides_teams_contribution_from_anonymous(
        self, client, baseball
    ):
        photo = PhotoFactory(sport=baseball, team=TeamFactory(sport=baseball))

        response = client.get(f"/photos/{photo.pk}/")

        assert response.status_code == 200
        assert response.context["can_add_teams"] is False


class TestTeamBlockNote:
    """Пояснение в блоке команд: основная команда здесь не единственная."""

    NOTE = "На снимке могут быть представители других команд"

    def test_note_is_shown_when_primary_team_is_set(self, client, user, baseball):
        team = TeamFactory(sport=baseball)
        photo = PhotoFactory(uploaded_by=user, sport=baseball, team=team)
        client.force_login(user)

        html = client.get(f"/photos/{photo.pk}/edit/").content.decode()

        assert self.NOTE in html
        # Пояснение идёт после названия команды: сначала человек видит,
        # какая команда уже указана, и только потом — про другие.
        assert html.index(team.name) < html.index(self.NOTE)

    def test_note_is_hidden_without_team(self, client, user, baseball):
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        client.force_login(user)

        html = client.get(f"/photos/{photo.pk}/edit/").content.decode()

        assert "Команды на фото" in html
        assert self.NOTE not in html

    def test_note_is_shown_on_contribute_page(self, client, user, baseball):
        """Партиал общий: вкладчик видит то же пояснение."""
        photo = PhotoFactory(
            uploaded_by=user,
            sport=baseball,
            team=TeamFactory(sport=baseball),
        )
        client.force_login(UserFactory())

        html = client.get(f"/photos/{photo.pk}/contribute/").content.decode()

        assert self.NOTE in html
