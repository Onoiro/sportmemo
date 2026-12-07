"""Вклад сообщества: счётчики, суточные лимиты и подписи.

Лимит считается только по чужим фото: автор заполняет свой альбом,
а доверенный автор и модератор отвечают за качество сами. Счётчики
читают существующие записи — историю фото и отметки людей, — поэтому
проверяется и порог, и то, что в счётчик не попадает лишнее.
"""

from datetime import timedelta

import pytest
from django.contrib.auth.models import AnonymousUser
from django.utils import timezone

from apps.accounts.services import anonymize_user
from apps.catalog.models import NameVisibility, Person
from apps.core.authors import user_label
from apps.core.models import Status
from apps.photos.contributions import (
    DAILY_FIELD_LIMIT,
    DAILY_PEOPLE_LIMIT,
    contributions_today,
    field_limit_reached,
    limits_apply,
    people_limit_reached,
    photo_contributors,
)
from apps.photos.forms import PhotoContributeForm
from apps.photos.models import Photo, PhotoPerson, PhotoTeam
from tests.factories import (
    CommentFactory,
    ModeratorFactory,
    PersonFactory,
    PhotoFactory,
    PhotoPersonFactory,
    TeamFactory,
    UserFactory,
)
from tests.utils import make_image_file

pytestmark = pytest.mark.django_db

DETAIL_URL = "/photos/{pk}/"
CONTRIBUTE_URL = "/photos/{pk}/contribute/"
ADD_URL = "/photos/{pk}/people/add/"
NEW_URL = "/photos/{pk}/people/new/"
TEAMS_ADD_URL = "/photos/{pk}/teams/add/"


def _published_person(first_name="Сергей", last_name="Иванов"):
    """Опубликованный человек с полным именем: его находит резолв."""
    return PersonFactory(
        first_name=first_name,
        last_name=last_name,
        name_visibility=NameVisibility.FULL,
        status=Status.PUBLISHED,
    )


def _spend_people_limit(contributor, count):
    """Отметить `count` людей на чужих фото от имени вкладчика."""
    author = UserFactory()
    for index in range(count):
        photo = PhotoFactory(uploaded_by=author)
        PhotoPersonFactory(
            photo=photo,
            person=_published_person(first_name=f"Имя{index}"),
            added_by=contributor,
        )


def _spend_fields(contributor, count):
    """Внести `count` изменённых полей в чужое фото от имени вкладчика.

    Одно сохранение меняет одну подпись: счётчик считает поля, а не
    сохранения, поэтому новая подпись на каждой итерации даёт ровно
    одно поле.
    """
    author = UserFactory()
    photo = PhotoFactory(uploaded_by=author, caption="")
    for index in range(count):
        photo._history_user = contributor
        photo.caption = f"Подпись {index}"
        photo.save(update_fields=["caption"])


def _spend_team_links(contributor, count):
    """Добавить `count` дополнительных команд на чужие фото."""
    author = UserFactory()
    for index in range(count):
        photo = PhotoFactory(uploaded_by=author)
        team = TeamFactory(
            sport=photo.sport,
            status=Status.PUBLISHED,
            name=f"Команда вклада {index}",
        )
        PhotoTeam.objects.create(photo=photo, team=team, added_by=contributor)


def _published_team(photo, name="Вторая команда"):
    """Опубликованная команда вида спорта фото: её находит резолв."""
    return TeamFactory(sport=photo.sport, status=Status.PUBLISHED, name=name)


class TestContributionsToday:
    """Счётчик вклада: поля и люди, только чужие фото и только за сутки."""

    def test_edit_counts_fields_not_saves(self, db):
        """Подпись и год в одной правке — два поля, а не одно сохранение."""
        contributor = UserFactory()
        photo = PhotoFactory(uploaded_by=UserFactory(), caption="", year=None)
        photo._history_user = contributor
        photo.caption = "Новая подпись"
        photo.year = 1994
        photo.save(update_fields=["caption", "year"])

        assert contributions_today(contributor).fields == 2

    def test_own_photo_is_not_counted(self, db):
        """Свой альбом — авторская работа, а не вклад."""
        contributor = UserFactory()
        photo = PhotoFactory(uploaded_by=contributor, caption="")
        photo._history_user = contributor
        photo.caption = "Своя подпись"
        photo.save(update_fields=["caption"])

        assert contributions_today(contributor).fields == 0

    def test_person_mark_on_foreign_photo_counts(self, db):
        """Одна отметка на чужом фото — один человек."""
        contributor = UserFactory()
        photo = PhotoFactory(uploaded_by=UserFactory())
        PhotoPersonFactory(photo=photo, person=PersonFactory(), added_by=contributor)

        assert contributions_today(contributor).people == 1

    def test_person_mark_on_own_photo_is_not_counted(self, db):
        """Отметка на своём фото лимит не расходует."""
        contributor = UserFactory()
        photo = PhotoFactory(uploaded_by=contributor)
        PhotoPersonFactory(photo=photo, person=PersonFactory(), added_by=contributor)

        assert contributions_today(contributor).people == 0

    def test_old_record_is_not_counted(self, db):
        """Окно скользящее: правка старше суток из счётчика уходит."""
        contributor = UserFactory()
        photo = PhotoFactory(uploaded_by=UserFactory(), caption="")
        photo._history_user = contributor
        photo.caption = "Старая подпись"
        photo.save(update_fields=["caption"])
        Photo.history.model.objects.filter(history_user=contributor).update(
            history_date=timezone.now() - timedelta(hours=25)
        )

        assert contributions_today(contributor).fields == 0

    def test_creation_record_is_not_counted(self, db, baseball):
        """Создание фото — не правка, даже если пользователь записан."""
        contributor = UserFactory()
        photo = Photo(
            sport=baseball,
            title="Новое фото",
            original=make_image_file(),
            uploaded_by=UserFactory(),
            rights_confirmed=True,
        )
        photo._history_user = contributor
        photo.save()

        assert contributions_today(contributor).fields == 0

    def test_record_without_user_is_not_counted(self, db):
        """Служебное сохранение нельзя приписать вкладчику."""
        contributor = UserFactory()
        photo = PhotoFactory(uploaded_by=UserFactory(), caption="")
        photo._history_user = contributor
        photo.caption = "Вклад"
        photo.save(update_fields=["caption"])
        # Вне запроса `_history_user` нет: так сохраняет команда или админка.
        del photo._history_user
        photo.caption = "Служебная правка"
        photo.save(update_fields=["caption"])

        assert contributions_today(contributor).fields == 1


class TestContributionLimits:
    """Пороги лимита и люди, на которых он не действует."""

    def test_fields_below_limit(self, db):
        """29 полей — порог ещё не достигнут."""
        contributor = UserFactory()
        _spend_fields(contributor, DAILY_FIELD_LIMIT - 1)
        photo = PhotoFactory(uploaded_by=UserFactory())

        assert not field_limit_reached(contributor, photo)

    def test_fields_at_limit(self, db):
        """30 полей — следующая правка блокируется."""
        contributor = UserFactory()
        _spend_fields(contributor, DAILY_FIELD_LIMIT)
        photo = PhotoFactory(uploaded_by=UserFactory())

        assert field_limit_reached(contributor, photo)

    def test_people_below_limit(self, db):
        """19 человек — порог ещё не достигнут."""
        contributor = UserFactory()
        _spend_people_limit(contributor, DAILY_PEOPLE_LIMIT - 1)
        photo = PhotoFactory(uploaded_by=UserFactory())

        assert not people_limit_reached(contributor, photo)

    def test_people_at_limit(self, db):
        """20 человек — следующая отметка блокируется."""
        contributor = UserFactory()
        _spend_people_limit(contributor, DAILY_PEOPLE_LIMIT)
        photo = PhotoFactory(uploaded_by=UserFactory())

        assert people_limit_reached(contributor, photo)

    def test_author_is_exempt_on_own_photo(self, db):
        """Автор заполняет свой альбом без предела."""
        author = UserFactory()
        photo = PhotoFactory(uploaded_by=author)
        _spend_fields(author, DAILY_FIELD_LIMIT)
        _spend_people_limit(author, DAILY_PEOPLE_LIMIT)

        assert not field_limit_reached(author, photo)
        assert not people_limit_reached(author, photo)

    def test_trusted_and_moderator_are_exempt(self, db):
        """Доверенный автор и модератор за качество отвечают сами."""
        trusted = UserFactory(is_trusted=True)
        moderator = ModeratorFactory()
        _spend_fields(trusted, DAILY_FIELD_LIMIT)
        _spend_people_limit(moderator, DAILY_PEOPLE_LIMIT)
        photo = PhotoFactory(uploaded_by=UserFactory())

        assert not field_limit_reached(trusted, photo)
        assert not people_limit_reached(moderator, photo)

    def test_anonymous_is_not_limited(self, db):
        """Аноним ничего не дополняет, и лимит к нему не применяется."""
        photo = PhotoFactory(uploaded_by=UserFactory())
        anonymous = AnonymousUser()

        assert not limits_apply(anonymous, photo)
        assert not field_limit_reached(anonymous, photo)
        assert not people_limit_reached(anonymous, photo)


class TestContributeFormLimit:
    """Лимит полей в форме дополнения и на странице."""

    def test_form_blocks_at_limit(self, db):
        """На пороге форма невалидна, фото не меняется."""
        contributor = UserFactory()
        _spend_fields(contributor, DAILY_FIELD_LIMIT)
        # `title` пуст: правило неполноты считает подпись заполненной при
        # любом из двух текстов, и с заголовком поле ушло бы из формы.
        photo = PhotoFactory(uploaded_by=UserFactory(), title="", caption="")

        form = PhotoContributeForm(
            {"caption": "Новая подпись"}, instance=photo, user=contributor
        )

        assert not form.is_valid()
        assert "За сутки" in form.non_field_errors()[0]
        photo.refresh_from_db()
        assert photo.caption == ""

    def test_form_saves_below_limit(self, db):
        """На один шаг меньше порога правка сохраняется."""
        contributor = UserFactory()
        _spend_fields(contributor, DAILY_FIELD_LIMIT - 1)
        photo = PhotoFactory(uploaded_by=UserFactory(), title="", caption="")

        form = PhotoContributeForm(
            {"caption": "Новая подпись"}, instance=photo, user=contributor
        )

        assert form.is_valid()
        form.save()
        photo.refresh_from_db()
        assert photo.caption == "Новая подпись"

    def test_author_saves_own_photo_at_limit(self, db):
        """Автор не ограничен и на своём фото проходит порог."""
        author = UserFactory()
        _spend_fields(author, DAILY_FIELD_LIMIT)
        photo = PhotoFactory(uploaded_by=author, title="", caption="")

        form = PhotoContributeForm(
            {"caption": "Своя подпись"}, instance=photo, user=author
        )

        assert form.is_valid()

    def test_page_shows_form_at_limit(self, client, other_user, baseball):
        """GET при исчерпанном лимите форму показывает: человек читает её."""
        _spend_fields(other_user, DAILY_FIELD_LIMIT)
        photo = PhotoFactory(
            uploaded_by=UserFactory(), sport=baseball, title="", caption=""
        )
        client.force_login(other_user)

        response = client.get(CONTRIBUTE_URL.format(pk=photo.pk))

        assert response.status_code == 200
        assert 'name="caption"' in response.content.decode()

    def test_post_at_limit_keeps_photo(self, client, other_user, baseball):
        """POST при лимите объясняет отказ и не пишет поле."""
        _spend_fields(other_user, DAILY_FIELD_LIMIT)
        photo = PhotoFactory(
            uploaded_by=UserFactory(), sport=baseball, title="", caption=""
        )
        client.force_login(other_user)

        response = client.post(
            CONTRIBUTE_URL.format(pk=photo.pk), {"caption": "Новая подпись"}
        )

        assert response.status_code == 200
        assert "За сутки" in response.content.decode()
        photo.refresh_from_db()
        assert photo.caption == ""


class TestPeopleLimit:
    """Суточный предел добавленных людей в двух представлениях."""

    def test_add_stops_at_limit(self, client, other_user, baseball):
        """Двадцатая отметка блокирует следующую и объясняет отказ."""
        _spend_people_limit(other_user, DAILY_PEOPLE_LIMIT)
        photo = PhotoFactory(uploaded_by=UserFactory(), sport=baseball)
        person = _published_person()
        client.force_login(other_user)

        response = client.post(
            ADD_URL.format(pk=photo.pk),
            {"person_name": person.full_name, "role": "player"},
            follow=True,
        )

        assert "За сутки можно добавить" in response.content.decode()
        assert not PhotoPerson.objects.filter(photo=photo, person=person).exists()

    def test_add_works_below_limit(self, client, other_user, baseball):
        """На одну отметку меньше порога — вклад проходит."""
        _spend_people_limit(other_user, DAILY_PEOPLE_LIMIT - 1)
        photo = PhotoFactory(uploaded_by=UserFactory(), sport=baseball)
        person = _published_person()
        client.force_login(other_user)

        response = client.post(
            ADD_URL.format(pk=photo.pk),
            {"person_name": person.full_name, "role": "player"},
        )

        assert response.status_code == 302
        assert PhotoPerson.objects.filter(photo=photo, person=person).exists()

    def test_create_stops_at_limit(self, client, other_user, baseball):
        """Новый человек тоже не заводится: иначе лимит обходился бы им."""
        _spend_people_limit(other_user, DAILY_PEOPLE_LIMIT)
        photo = PhotoFactory(uploaded_by=UserFactory(), sport=baseball)
        client.force_login(other_user)

        response = client.post(
            NEW_URL.format(pk=photo.pk),
            {"first_name": "Пётр", "last_name": "Сидоров", "role": "player"},
            follow=True,
        )

        assert "За сутки можно добавить" in response.content.decode()
        assert not Person.objects.filter(
            first_name="Пётр", last_name="Сидоров"
        ).exists()

    def test_author_is_not_limited(self, client, baseball):
        """Автор заполняет свой альбом: предел к нему не применяется."""
        author = UserFactory()
        _spend_people_limit(author, DAILY_PEOPLE_LIMIT)
        photo = PhotoFactory(uploaded_by=author, sport=baseball)
        person = _published_person()
        client.force_login(author)

        response = client.post(
            ADD_URL.format(pk=photo.pk),
            {"person_name": person.full_name, "role": "player"},
        )

        assert response.status_code == 302
        assert PhotoPerson.objects.filter(photo=photo, person=person).exists()


class TestTeamContribution:
    """Дополнительная команда считается полем суточного лимита."""

    def test_team_link_counts_as_field(self, db):
        """Добавленная команда — один пункт вклада."""
        contributor = UserFactory()
        _spend_team_links(contributor, 1)

        assert contributions_today(contributor).teams == 1

    def test_team_link_on_own_photo_is_not_counted(self, db):
        """Команда на своём фото — авторская работа, а не вклад."""
        contributor = UserFactory()
        photo = PhotoFactory(uploaded_by=contributor)
        PhotoTeam.objects.create(
            photo=photo, team=_published_team(photo), added_by=contributor
        )

        assert contributions_today(contributor).teams == 0

    def test_old_team_link_is_not_counted(self, db):
        """Связь старше суток из окна уходит."""
        contributor = UserFactory()
        photo = PhotoFactory(uploaded_by=UserFactory())
        link = PhotoTeam.objects.create(
            photo=photo, team=_published_team(photo), added_by=contributor
        )
        PhotoTeam.objects.filter(pk=link.pk).update(
            added_at=timezone.now() - timedelta(hours=25)
        )

        assert contributions_today(contributor).teams == 0

    def test_teams_fill_the_field_limit(self, db):
        """29 полей и команда дают порог: лимит общий, а не отдельный."""
        contributor = UserFactory()
        _spend_fields(contributor, DAILY_FIELD_LIMIT - 1)
        _spend_team_links(contributor, 1)
        photo = PhotoFactory(uploaded_by=UserFactory())

        assert field_limit_reached(contributor, photo)

    def test_below_limit_allows_add(self, client, other_user, baseball):
        """На один пункт меньше порога — команда добавляется."""
        _spend_fields(other_user, DAILY_FIELD_LIMIT - 1)
        photo = PhotoFactory(uploaded_by=UserFactory(), sport=baseball)
        team = _published_team(photo)
        client.force_login(other_user)

        response = client.post(
            TEAMS_ADD_URL.format(pk=photo.pk), {"team_name": team.full_name}
        )

        assert response.status_code == 302
        assert PhotoTeam.objects.filter(photo=photo, team=team).exists()

    def test_add_stops_at_limit(self, client, other_user, baseball):
        """На пороге команда не добавляется, отказ объяснён."""
        _spend_fields(other_user, DAILY_FIELD_LIMIT)
        photo = PhotoFactory(uploaded_by=UserFactory(), sport=baseball)
        team = _published_team(photo)
        client.force_login(other_user)

        response = client.post(
            TEAMS_ADD_URL.format(pk=photo.pk),
            {"team_name": team.full_name},
            follow=True,
        )

        assert "За сутки можно добавить" in response.content.decode()
        assert not PhotoTeam.objects.filter(photo=photo, team=team).exists()

    def test_author_is_not_limited(self, client, baseball):
        """Автор заполняет свой альбом без предела."""
        author = UserFactory()
        _spend_fields(author, DAILY_FIELD_LIMIT)
        _spend_team_links(author, DAILY_FIELD_LIMIT)
        photo = PhotoFactory(uploaded_by=author, sport=baseball)
        team = _published_team(photo)
        client.force_login(author)

        response = client.post(
            TEAMS_ADD_URL.format(pk=photo.pk), {"team_name": team.full_name}
        )

        assert response.status_code == 302
        assert PhotoTeam.objects.filter(photo=photo, team=team).exists()

    def test_trusted_and_moderator_are_exempt(self, db):
        """Доверенный автор и модератор лимитом не ограничены."""
        trusted = UserFactory(is_trusted=True)
        moderator = ModeratorFactory()
        _spend_fields(trusted, DAILY_FIELD_LIMIT)
        _spend_team_links(moderator, DAILY_FIELD_LIMIT)
        photo = PhotoFactory(uploaded_by=UserFactory())

        assert not field_limit_reached(trusted, photo)
        assert not field_limit_reached(moderator, photo)


class TestPhotoContributors:
    """Список подписей вкладчиков, собранный из истории и отметок."""

    def test_field_contributor_is_listed(self, db):
        """Кто дополнил поле — виден."""
        contributor = UserFactory(display_name="Анна Петрова")
        photo = PhotoFactory(uploaded_by=UserFactory(), caption="")
        photo._history_user = contributor
        photo.caption = "Дополнено"
        photo.save(update_fields=["caption"])

        assert photo_contributors(photo) == ["Анна Петрова"]

    def test_people_contributor_is_listed(self, db):
        """Кто отметил человека — тоже виден."""
        contributor = UserFactory(display_name="Борис Орлов")
        photo = PhotoFactory(uploaded_by=UserFactory())
        PhotoPersonFactory(photo=photo, person=PersonFactory(), added_by=contributor)

        assert photo_contributors(photo) == ["Борис Орлов"]

    def test_team_contributor_is_listed(self, db):
        """Кто добавил вторую команду — тоже виден."""
        contributor = UserFactory(display_name="Борис Орлов")
        photo = PhotoFactory(uploaded_by=UserFactory())
        PhotoTeam.objects.create(
            photo=photo, team=_published_team(photo), added_by=contributor
        )

        assert photo_contributors(photo) == ["Борис Орлов"]

    def test_author_team_link_is_not_listed(self, db):
        """Автор добавил команду в свой альбом — это не вклад."""
        author = UserFactory(display_name="Автор Снимка")
        photo = PhotoFactory(uploaded_by=author)
        PhotoTeam.objects.create(
            photo=photo, team=_published_team(photo), added_by=author
        )

        assert photo_contributors(photo) == []

    def test_same_person_is_listed_once(self, db):
        """Поля и люди одного вкладчика дают одну подпись."""
        contributor = UserFactory(display_name="Анна Петрова")
        photo = PhotoFactory(uploaded_by=UserFactory(), caption="")
        photo._history_user = contributor
        photo.caption = "Дополнено"
        photo.save(update_fields=["caption"])
        PhotoPersonFactory(photo=photo, person=PersonFactory(), added_by=contributor)

        assert photo_contributors(photo) == ["Анна Петрова"]

    def test_anonymized_contributor_is_neutral(self, db):
        """Стёртое имя не возвращается на публичную страницу."""
        contributor = UserFactory(display_name="Анна Петрова")
        photo = PhotoFactory(uploaded_by=UserFactory())
        PhotoPersonFactory(photo=photo, person=PersonFactory(), added_by=contributor)
        anonymize_user(contributor)

        assert photo_contributors(photo) == ["Удалённый пользователь"]


class TestPhotoContributorsBlock:
    """Блок «Подпись дополнили» на странице фото."""

    def test_block_is_hidden_without_contribution(self, client, baseball):
        """Без вклада блока нет: пустая строка хуже её отсутствия."""
        photo = PhotoFactory(uploaded_by=UserFactory(), sport=baseball)

        response = client.get(DETAIL_URL.format(pk=photo.pk))

        assert "Подпись дополнили" not in response.content.decode()

    def test_contributor_name_appears_after_contribution(self, client, baseball):
        """Второй аккаунт дополняет чужое фото — его имя видно на странице."""
        contributor = UserFactory(display_name="Анна Петрова")
        photo = PhotoFactory(uploaded_by=UserFactory(), sport=baseball, year=None)
        client.force_login(contributor)

        response = client.post(
            CONTRIBUTE_URL.format(pk=photo.pk), {"year": 1994}, follow=True
        )

        content = response.content.decode()
        assert "Подпись дополнили:" in content
        assert "Анна Петрова" in content

    def test_team_contributor_name_appears(self, client, baseball):
        """Кто добавил команду — виден в блоке «Подпись дополнили»."""
        contributor = UserFactory(display_name="Борис Орлов")
        photo = PhotoFactory(uploaded_by=UserFactory(), sport=baseball)
        team = _published_team(photo)
        client.force_login(contributor)

        response = client.post(
            TEAMS_ADD_URL.format(pk=photo.pk),
            {"team_name": team.full_name},
            follow=True,
        )

        block = response.content.decode().split("photo-detail__contributors")[1]
        assert "Борис Орлов" in block.split("</p>")[0]

    def test_author_is_not_listed(self, client, baseball):
        """Автор заполнял свой снимок, а не дополнял чужой."""
        author = UserFactory(display_name="Автор Снимка")
        photo = PhotoFactory(uploaded_by=author, sport=baseball, caption="")
        photo._history_user = author
        photo.save(update_fields=["caption"])

        response = client.get(DETAIL_URL.format(pk=photo.pk))

        assert "Автор Снимка" not in response.content.decode()

    def test_status_change_is_not_contribution(self, client, baseball):
        """Модератор, менявший только статус, подпись не дополнял."""
        moderator = UserFactory(display_name="Модератор Решений")
        photo = PhotoFactory(uploaded_by=UserFactory(), sport=baseball)
        photo._history_user = moderator
        photo.save(update_fields=["status"])

        response = client.get(DETAIL_URL.format(pk=photo.pk))

        assert "Модератор Решений" not in response.content.decode()

    def test_email_is_not_shown(self, client, baseball):
        """Пустой `display_name` даёт «Пользователь», а не адрес."""
        contributor = UserFactory(display_name="", email="secret@example.com")
        photo = PhotoFactory(uploaded_by=UserFactory(), sport=baseball, year=None)
        client.force_login(contributor)

        response = client.post(
            CONTRIBUTE_URL.format(pk=photo.pk), {"year": 1994}, follow=True
        )

        # Меню пользователя печатает его же адрес — проверяем только блок
        # вкладчиков, ради которого тест и написан.
        block = response.content.decode().split("photo-detail__contributors")[1]
        block = block.split("</p>")[0]
        assert "Пользователь" in block
        assert "secret@example.com" not in block


class TestUserLabel:
    """Общая публичная подпись пользователя без email."""

    def test_display_name_is_used(self, db):
        """Есть имя — подпись это имя."""
        assert user_label(UserFactory(display_name="Андрей")) == "Андрей"

    def test_empty_name_gives_generic_label(self, db):
        """Пустое имя не печатает адрес."""
        user = UserFactory(display_name="", email="secret@example.com")

        assert user_label(user) == "Пользователь"

    def test_anonymized_user_is_neutral(self, db):
        """Анонимизированный подписан нейтрально."""
        user = UserFactory(display_name="Анна Петрова")
        anonymize_user(user)

        assert user_label(user) == "Удалённый пользователь"

    def test_comment_label_uses_shared_rule(self, db):
        """Комментарий берёт подпись из того же правила."""
        photo = PhotoFactory()
        author = UserFactory(display_name="", email="secret@example.com")
        comment = CommentFactory(author=author, object_id=photo.pk)

        assert comment.author_label == "Пользователь"
        assert author.email not in comment.author_label
