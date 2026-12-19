"""Правило «какие сведения фото ещё пусты».

Проверяется один модуль: форма дополнения, ссылка на странице фото и блок
6.3 будут брать ответ отсюда, поэтому «пусто» должно значить одно и то же
во всех точках.
"""

import pytest
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import FieldError
from django.db.models import Exists, OuterRef
from django.urls import reverse

from apps.core.models import Status
from apps.moderation.models import ReportReason, ReportStatus
from apps.photos.completeness import (
    MISSING_KEYS,
    PEOPLE_KEY,
    MissingItem,
    empty_fields_q,
    incomplete_q,
    is_filled,
    is_incomplete,
    missing_items,
)
from apps.photos.forms import PhotoContributeForm
from apps.photos.models import Photo, PhotoPerson, PhotoTeam, Source, SourceOrigin
from apps.photos.services import can_contribute_photo
from tests.factories import (
    EventFactory,
    ModeratorFactory,
    PersonFactory,
    PhotoFactory,
    PhotoPersonFactory,
    ReportFactory,
    SourceFactory,
    SportFactory,
    TeamFactory,
    UserFactory,
)
from tests.utils import make_upload

pytestmark = pytest.mark.django_db


def test_empty_photo_lists_all_five_items():
    """Пустое фото даёт все пять пунктов в порядке формы."""
    photo = PhotoFactory(
        title="",
        caption="",
        year=None,
        taken_date=None,
        team=None,
        event=None,
        source=None,
        source_origin="",
    )

    items = missing_items(photo)

    assert [item.key for item in items] == list(MISSING_KEYS)
    assert all(isinstance(item, MissingItem) for item in items)
    assert [str(item.label) for item in items] == [
        "Год",
        "Команда",
        "Событие",
        "Подпись",
        "Источник",
    ]


def test_filled_year_removes_year_item():
    """Заполненный год убирает только пункт «Год»."""
    photo = PhotoFactory(title="", year=1994)

    keys = [item.key for item in missing_items(photo)]

    assert "year" not in keys
    assert len(keys) == len(MISSING_KEYS) - 1


def test_whitespace_caption_is_not_filled():
    """Подпись из пробелов — не заполнение."""
    photo = PhotoFactory(title="", caption="   ")

    assert is_filled(photo, "caption") is False
    assert "caption" in [item.key for item in missing_items(photo)]


def test_whitespace_title_is_not_filled():
    """Заголовок из пробелов — не заполнение текста фото."""
    photo = PhotoFactory(title="  \t ", caption="")

    assert is_filled(photo, "caption") is False


def test_title_fills_caption():
    """Старый заголовок считается тем же текстом, что подпись."""
    photo = PhotoFactory(title="Финал 1994", caption="")

    assert is_filled(photo, "caption") is True
    assert "caption" not in [item.key for item in missing_items(photo)]


def test_caption_wins_over_title():
    """Подпись важнее заголовка: у фото один публичный текст."""
    photo = PhotoFactory(title="Старый заголовок", caption="Новая подпись")

    assert photo.display_caption == "Новая подпись"


def test_taken_date_is_not_a_completeness_item():
    """Дата съёмки больше не спрашивается у человека."""
    photo = PhotoFactory(taken_date=None)

    assert "taken_date" not in MISSING_KEYS
    with pytest.raises(ValueError):
        is_filled(photo, "taken_date")


def test_source_note_without_origin_is_not_filled():
    """Уточнение без происхождения не делает источник заполненным.

    `source_display()` такой текст не покажет, поэтому для человека
    источник остаётся незаполненным.
    """
    photo = PhotoFactory(source_origin="", source_note="Советский спорт")

    assert is_filled(photo, "source") is False


def test_bound_source_is_filled():
    """Привязанный справочник `Source` считается заполненным источником."""
    photo = PhotoFactory(source=SourceFactory(), source_origin="")

    assert is_filled(photo, "source") is True


def test_source_origin_is_filled():
    """Выбранное происхождение считается заполненным источником."""
    photo = PhotoFactory(source_origin=SourceOrigin.PERSONAL)

    assert is_filled(photo, "source") is True


def test_team_and_event_fill_their_items():
    """Команда и событие убирают свои пункты."""
    photo = PhotoFactory(team=TeamFactory(), event=EventFactory())

    filled = {key for key in MISSING_KEYS if is_filled(photo, key)}

    assert {"team", "event"} <= filled


def test_unknown_key_raises():
    """Неизвестный ключ — ошибка разработчика, а не тихое «пусто»."""
    photo = PhotoFactory()

    with pytest.raises(ValueError):
        is_filled(photo, "sport")


def test_is_incomplete_agrees_with_missing_items():
    """`is_incomplete` — это «список пустых пунктов не пуст»."""
    empty = PhotoFactory(title="", caption="", year=None)
    full = PhotoFactory(
        title="Финал",
        caption="Подача",
        year=1994,
        taken_date="1994-07-01",
        team=TeamFactory(),
        event=EventFactory(),
        source=SourceFactory(),
    )

    assert is_incomplete(empty) is True
    assert is_incomplete(full) is False
    assert is_incomplete(empty) is bool(missing_items(empty))
    assert is_incomplete(full) is bool(missing_items(full))


def test_has_people_false_adds_people_last():
    """Без отмеченных людей пункт «Люди на фото» стоит последним."""
    photo = PhotoFactory(
        title="Финал",
        caption="Подача",
        year=1994,
        taken_date="1994-07-01",
        team=TeamFactory(),
        event=EventFactory(),
        source=SourceFactory(),
    )

    items = missing_items(photo, has_people=False)

    assert [item.key for item in items] == [PEOPLE_KEY]
    assert str(items[-1].label) == "Люди на фото"


def test_has_people_true_keeps_seven_items():
    """Флаг по умолчанию не добавляет пункт про людей."""
    photo = PhotoFactory(
        title="",
        caption="",
        year=None,
        taken_date=None,
        team=None,
        event=None,
        source=None,
        source_origin="",
    )

    keys = [item.key for item in missing_items(photo, has_people=True)]

    assert keys == list(MISSING_KEYS)
    assert PEOPLE_KEY not in keys


def test_full_photo_without_people_is_incomplete():
    """Полное по полям фото без людей остаётся неполным."""
    photo = PhotoFactory(
        title="Финал",
        caption="Подача",
        year=1994,
        taken_date="1994-07-01",
        team=TeamFactory(),
        event=EventFactory(),
        source=SourceFactory(),
    )

    assert is_incomplete(photo, has_people=False) is True
    assert is_incomplete(photo, has_people=True) is False


def test_empty_fields_q_ignores_people():
    """`empty_fields_q()` спрашивает только про поля данных."""
    full = PhotoFactory(
        title="Финал",
        caption="Подача",
        year=1994,
        taken_date="1994-07-01",
        team=TeamFactory(),
        event=EventFactory(),
        source=SourceFactory(),
    )

    assert Photo.objects.filter(empty_fields_q(), pk=full.pk).exists() is False


def test_incomplete_q_agrees_with_missing_items():
    """SQL-копия правила совпадает с Python-правилом на матрице фото."""
    empty = PhotoFactory(
        title="",
        caption="",
        year=None,
        taken_date=None,
        team=None,
        event=None,
        source=None,
        source_origin="",
    )
    full_with_people = PhotoFactory(
        title="Финал",
        caption="Подача",
        year=1994,
        taken_date="1994-07-01",
        team=TeamFactory(),
        event=EventFactory(),
        source=SourceFactory(),
    )
    PhotoPersonFactory(photo=full_with_people, person=PersonFactory())
    full_without_people = PhotoFactory(
        title="Разминка",
        caption="Подача",
        year=1995,
        taken_date="1995-07-01",
        team=TeamFactory(),
        event=EventFactory(),
        source=SourceFactory(),
    )
    whitespace_title = PhotoFactory(
        title="   ",
        caption="Подача",
        year=1996,
        taken_date="1996-07-01",
        team=TeamFactory(),
        event=EventFactory(),
        source=SourceFactory(),
    )
    source_note_only = PhotoFactory(
        title="Финал",
        caption="Подача",
        year=1997,
        taken_date="1997-07-01",
        team=TeamFactory(),
        event=EventFactory(),
        source=None,
        source_origin="",
        source_note="Советский спорт",
    )
    photos = [
        empty,
        full_with_people,
        full_without_people,
        whitespace_title,
        source_note_only,
    ]

    annotated = Photo.objects.annotate(
        has_people=Exists(PhotoPerson.objects.filter(photo=OuterRef("pk")))
    )
    selected = set(annotated.filter(incomplete_q()).values_list("pk", flat=True))
    expected = {
        photo.pk
        for photo in photos
        if is_incomplete(photo, has_people=photo.photo_persons.exists())
    }

    assert selected == expected


def test_incomplete_q_without_annotation_raises():
    """Без аннотации `has_people` отбор падает, а не врёт молча."""
    with pytest.raises(FieldError):
        list(Photo.objects.filter(incomplete_q()))


def test_anonymous_cannot_contribute():
    """Аноним не дополняет даже опубликованное фото."""
    photo = PhotoFactory()

    assert can_contribute_photo(None, photo) is False


def test_authenticated_user_can_contribute_to_published_photo():
    """Любой вошедший дополняет чужое опубликованное фото."""
    photo = PhotoFactory()
    user = UserFactory()

    assert can_contribute_photo(user, photo) is True


def test_stranger_cannot_contribute_to_draft():
    """Чужой черновик не дополняет посторонний."""
    photo = PhotoFactory(status=Status.DRAFT)
    user = UserFactory()

    assert can_contribute_photo(user, photo) is False


def test_author_can_contribute_to_own_draft():
    """Автор дополняет свой черновик."""
    photo = PhotoFactory(status=Status.DRAFT)

    assert can_contribute_photo(photo.uploaded_by, photo) is True


def test_moderator_can_contribute_to_foreign_draft():
    """Модератор дополняет чужой черновик своего вида спорта."""
    photo = PhotoFactory(status=Status.DRAFT)
    moderator = ModeratorFactory(moderated_sports=[photo.sport])

    assert can_contribute_photo(moderator, photo) is True


def test_moderator_outside_scope_cannot_contribute_to_draft():
    """Модератор чужого вида спорта черновик не дополняет."""
    photo = PhotoFactory(status=Status.DRAFT)
    other_sport = SportFactory(name="Софтбол", slug="softball")
    moderator = ModeratorFactory(moderated_sports=[other_sport])

    assert can_contribute_photo(moderator, photo) is False


def test_hidden_photo_is_closed_to_strangers_but_open_to_author():
    """Скрытое фото: постороннему нельзя, автору можно."""
    photo = PhotoFactory(status=Status.HIDDEN)
    stranger = UserFactory()

    assert can_contribute_photo(stranger, photo) is False
    assert can_contribute_photo(photo.uploaded_by, photo) is True


def test_trusted_author_contributes_only_to_published():
    """Доверенный автор — обычный вкладчик: чужой черновик закрыт.

    Доверие ускоряет публикацию своего, но прав модератора не даёт.
    """
    draft = PhotoFactory(status=Status.DRAFT)
    published = PhotoFactory()
    trusted = UserFactory(is_trusted=True)

    assert can_contribute_photo(trusted, draft) is False
    assert can_contribute_photo(trusted, published) is True


def _empty_photo(user, sport, **kwargs):
    """Опубликованное фото без сведений: с него начинает вкладчик."""
    defaults = {
        "sport": sport,
        "uploaded_by": user,
        "title": "",
        "caption": "",
        "year": None,
        "taken_date": None,
        "team": None,
        "event": None,
        "source": None,
        "source_origin": "",
        "source_note": "",
    }
    defaults.update(kwargs)
    return PhotoFactory(**defaults)


class TestPhotoContributeForm:
    """Форма показывает и принимает только пустые поля."""

    def test_filled_field_is_hidden(self, user, baseball):
        photo = _empty_photo(user, baseball, title="Финал", year=1994)

        form = PhotoContributeForm(instance=photo, user=user)

        assert "caption" not in form.fields
        assert "year" not in form.fields
        assert "team_name" in form.fields

    def test_full_photo_has_no_fields(self, user, baseball):
        """У полного фото формы нет, и ссылка на странице не нужна."""
        photo = PhotoFactory(
            sport=baseball,
            uploaded_by=user,
            title="Финал",
            caption="Подача",
            year=1994,
            taken_date="1994-07-01",
            team=TeamFactory(sport=baseball),
            event=EventFactory(sport=baseball),
            source=SourceFactory(),
        )

        form = PhotoContributeForm(instance=photo, user=user)

        assert not form.fields
        assert PhotoContributeForm.has_fields_for(photo) is False

    def test_empty_photo_has_fields(self, user, baseball):
        """Пустое фото даёт все поля формы и разрешает ссылку."""
        photo = _empty_photo(user, baseball)

        form = PhotoContributeForm(instance=photo, user=user)

        assert set(form.fields) == set(PhotoContributeForm.CONTRIBUTE_FIELDS)
        assert PhotoContributeForm.has_fields_for(photo) is True

    def test_empty_field_is_filled(self, user, baseball):
        """Пустое поле заполняется и сохраняется в базу."""
        photo = _empty_photo(user, baseball)
        form = PhotoContributeForm(
            data={"caption": "Подача"},
            instance=photo,
            user=user,
        )

        assert form.is_valid(), form.errors
        form.save()

        photo.refresh_from_db()
        assert photo.caption == "Подача"
        assert form.has_changes is True

    def test_forged_post_does_not_overwrite_filled_field(self, user, baseball):
        """Подделанный POST не перезаписывает заполненное поле."""
        photo = _empty_photo(user, baseball, title="Финал")
        form = PhotoContributeForm(
            data={"caption": "Другое название"},
            instance=photo,
            user=user,
        )

        assert form.is_valid(), form.errors
        form.save()

        photo.refresh_from_db()
        assert photo.caption == ""
        assert form.has_changes is False

    def test_team_and_event_are_resolved_by_name(self, user, baseball):
        """Команда и событие вводятся названием, как на полной правке."""
        team = TeamFactory(sport=baseball, status=Status.PUBLISHED)
        event = EventFactory(sport=baseball, status=Status.PUBLISHED)
        photo = _empty_photo(user, baseball)
        form = PhotoContributeForm(
            data={"team_name": team.full_name, "event_name": str(event)},
            instance=photo,
            user=user,
        )

        assert form.is_valid(), form.errors
        form.save()

        photo.refresh_from_db()
        assert photo.team_id == team.pk
        assert photo.event_id == event.pk

    def test_unknown_name_gives_error_and_unresolved(self, user, baseball):
        """Ненайденное название — ошибка и повод для ссылки «создать»."""
        photo = _empty_photo(user, baseball)
        form = PhotoContributeForm(
            data={"team_name": "Нет такой команды"},
            instance=photo,
            user=user,
        )

        assert not form.is_valid()
        assert "team_name" in form.errors
        assert form.unresolved["team_name"] == "Нет такой команды"

    def test_source_is_not_created(self, user, baseball):
        """Свободный текст источника не заводит запись в справочнике."""
        photo = _empty_photo(user, baseball)
        before = Source.objects.count()
        form = PhotoContributeForm(
            data={"source_origin": SourceOrigin.PERSONAL},
            instance=photo,
            user=user,
        )

        assert form.is_valid(), form.errors
        form.save()

        assert Source.objects.count() == before
        photo.refresh_from_db()
        assert photo.source_origin == SourceOrigin.PERSONAL

    def test_source_note_is_not_in_the_form(self, user, baseball):
        """Уточнение — вопрос к автору, а не к вкладчику.

        Откуда снимок, вкладчик обычно не знает, а подпись «Уточнение»
        без контекста непонятна. Поле осталось в полной правке.
        """
        photo = _empty_photo(user, baseball)

        form = PhotoContributeForm(instance=photo, user=user)

        assert "source_origin" in form.fields
        assert "source_note" not in form.fields

    def test_forged_source_note_is_not_saved(self, user, baseball):
        """Подделанный POST не записывает уточнение через вклад."""
        photo = _empty_photo(user, baseball)
        form = PhotoContributeForm(
            data={
                "source_origin": SourceOrigin.PERSONAL,
                "source_note": "Советский спорт, 1994",
            },
            instance=photo,
            user=user,
        )

        assert form.is_valid(), form.errors
        form.save()

        photo.refresh_from_db()
        assert photo.source_origin == SourceOrigin.PERSONAL
        assert photo.source_note == ""

    def test_taken_date_is_not_in_the_form(self, user, baseball):
        """Точная дата осталась историческим полем админки."""
        photo = _empty_photo(user, baseball)
        form = PhotoContributeForm(instance=photo, user=user)

        assert "taken_date" not in form.fields
        assert "title" not in form.fields

    def test_save_does_not_touch_team_when_field_absent(self, user, baseball):
        """Отсутствующее в форме поле не отвязывает команду."""
        team = TeamFactory(sport=baseball)
        photo = _empty_photo(user, baseball, team=team)
        form = PhotoContributeForm(
            data={"caption": "Финал"},
            instance=photo,
            user=user,
        )

        assert "team_name" not in form.fields
        assert form.is_valid(), form.errors
        form.save()

        photo.refresh_from_db()
        assert photo.team_id == team.pk

    def test_save_writes_one_history_record(self, user, baseball):
        """`update_fields` даёт одну запись истории, а не две."""
        photo = _empty_photo(user, baseball)
        before = photo.history.count()
        form = PhotoContributeForm(
            data={"caption": "Финал"},
            instance=photo,
            user=user,
        )

        assert form.is_valid(), form.errors
        form.save()

        assert photo.history.count() == before + 1

    def test_filled_since_open_is_dropped(self, user, baseball):
        """Поле, заполненное после открытия страницы, не перезаписывается."""
        photo = _empty_photo(user, baseball)
        form = PhotoContributeForm(
            data={"caption": "Чужой текст"},
            instance=photo,
            user=user,
        )
        # Другой человек заполнил заголовок, пока страница была открыта.
        Photo.objects.filter(pk=photo.pk).update(title="Заголовок модератора")

        assert form.is_valid(), form.errors
        form.save()

        photo.refresh_from_db()
        assert photo.title == "Заголовок модератора"
        assert photo.caption == ""
        assert form.has_changes is False


LOGIN_URL = "/accounts/login/"


def _contribute_url(photo):
    return reverse("photos:photo_contribute", args=[photo.pk])


def _correction(photo, reason=ReportReason.WRONG_DATA):
    """Уточнение к сведениям фото: тип цели и вид спорта — из фото."""
    return ReportFactory(
        content_type=ContentType.objects.get_for_model(photo),
        object_id=photo.pk,
        sport=photo.sport,
        reporter=UserFactory(),
        reason=reason,
    )


class TestPhotoContributePage:
    """Страница дополнения: доступ, отсев полей и сохранение."""

    def test_anonymous_is_redirected_to_login(self, client, baseball):
        photo = _empty_photo(UserFactory(), baseball)

        response = client.get(_contribute_url(photo))

        assert response.status_code == 302
        assert response["Location"] == f"{LOGIN_URL}?next={_contribute_url(photo)}"

    def test_stranger_gets_404_for_foreign_draft(self, client, baseball):
        """Чужой черновик не открывается и по прямому адресу."""
        photo = PhotoFactory(sport=baseball, status=Status.DRAFT)
        client.force_login(UserFactory())

        assert client.get(_contribute_url(photo)).status_code == 404

    def test_signed_in_user_opens_published_photo(self, client, baseball):
        """Любой вошедший открывает дополнение чужого опубликованного фото."""
        photo = _empty_photo(UserFactory(), baseball)
        client.force_login(UserFactory())

        response = client.get(_contribute_url(photo))

        assert response.status_code == 200
        assert "caption" in response.context["form"].fields
        assert "title" not in response.context["form"].fields

    def test_author_and_moderator_open_draft(self, client, baseball):
        """Свой черновик дополняет автор, чужой — модератор области."""
        photo = PhotoFactory(sport=baseball, status=Status.DRAFT)
        moderator = ModeratorFactory(moderated_sports=[baseball])

        client.force_login(photo.uploaded_by)
        assert client.get(_contribute_url(photo)).status_code == 200

        client.force_login(moderator)
        assert client.get(_contribute_url(photo)).status_code == 200

    def test_page_is_noindex_and_not_cached(self, client, baseball):
        photo = _empty_photo(UserFactory(), baseball)
        client.force_login(UserFactory())

        response = client.get(_contribute_url(photo))

        assert 'content="noindex, nofollow"' in response.content.decode()
        assert "no-cache" in response["Cache-Control"]

    def test_full_photo_shows_message_without_form(self, client, baseball):
        """У полного фото формы нет: дополнить нечего."""
        photo = PhotoFactory(
            sport=baseball,
            title="Финал",
            caption="Подача",
            year=1994,
            taken_date="1994-07-01",
            team=TeamFactory(sport=baseball),
            event=EventFactory(sport=baseball),
            source=SourceFactory(),
        )
        client.force_login(UserFactory())

        response = client.get(_contribute_url(photo))

        assert response.status_code == 200
        assert not response.context["form"].fields
        assert "Все основные сведения уже заполнены." in response.content.decode()

    def test_post_saves_and_returns_to_photo(self, client, baseball):
        photo = _empty_photo(UserFactory(), baseball)
        client.force_login(UserFactory())

        response = client.post(
            _contribute_url(photo), {"caption": "Финал"}, follow=True
        )

        photo.refresh_from_db()
        assert photo.caption == "Финал"
        assert response.redirect_chain[-1][0] == reverse(
            "photos:photo_detail", args=[photo.pk]
        )
        assert "Спасибо! Сведения дополнены." in response.content.decode()

    def test_post_with_filled_field_does_not_change_db(self, client, baseball):
        """Подделанный POST не перезаписывает чужой вклад."""
        photo = _empty_photo(UserFactory(), baseball, caption="Финал")
        client.force_login(UserFactory())

        client.post(_contribute_url(photo), {"caption": "Другое название"})

        photo.refresh_from_db()
        assert photo.caption == "Финал"

    def test_team_query_prefills_name(self, client, baseball):
        """`?team=` подставляет название после создания команды."""
        team = TeamFactory(sport=baseball, status=Status.PUBLISHED)
        photo = _empty_photo(UserFactory(), baseball)
        client.force_login(UserFactory())

        response = client.get(_contribute_url(photo), {"team": team.pk})

        assert response.context["form"].initial["team_name"] == team.full_name

    def test_event_query_prefills_name(self, client, baseball):
        """`?event=` подставляет название после создания события."""
        event = EventFactory(sport=baseball, status=Status.PUBLISHED)
        photo = _empty_photo(UserFactory(), baseball)
        client.force_login(UserFactory())

        response = client.get(_contribute_url(photo), {"event": event.pk})

        assert response.context["form"].initial["event_name"] == str(event)

    def test_exif_year_is_initial_but_not_saved(self, client, baseball):
        """Год из файла стоит в поле, но в базу без подтверждения не идёт."""
        photo = _empty_photo(
            UserFactory(),
            baseball,
            exif={"DateTimeOriginal": "1994:05:01 12:00:00"},
        )
        client.force_login(UserFactory())

        response = client.get(_contribute_url(photo))

        assert response.context["form"].initial["year"] == 1994
        photo.refresh_from_db()
        assert photo.year is None

    def test_page_shows_only_empty_fields(self, client, baseball):
        """Заполненный текст фото в разметку не попадает, пустой — попадает."""
        photo = _empty_photo(UserFactory(), baseball, title="Финал")
        client.force_login(UserFactory())

        html = client.get(_contribute_url(photo)).content.decode()

        assert 'name="year"' in html
        assert 'name="caption"' not in html
        assert 'name="title"' not in html

    def test_full_photo_has_no_form(self, client, baseball):
        """У полного фото формы нет — только сообщение и ссылка назад."""
        photo = PhotoFactory(
            sport=baseball,
            title="Финал",
            caption="Подача",
            year=1994,
            taken_date="1994-07-01",
            team=TeamFactory(sport=baseball),
            event=EventFactory(sport=baseball),
            source=SourceFactory(),
        )
        client.force_login(UserFactory())

        html = client.get(_contribute_url(photo)).content.decode()

        assert '<form class="photo-details__form"' not in html
        assert "Все основные сведения уже заполнены." in html

    def test_edit_page_keeps_shared_field_partial(self, client, baseball):
        """Партиал полей работает и на полной правке: подсказки на месте."""
        photo = _empty_photo(UserFactory(), baseball)
        client.force_login(photo.uploaded_by)

        html = client.get(
            reverse("photos:photo_edit", args=[photo.pk])
        ).content.decode()

        assert 'name="caption"' in html
        assert 'name="title"' not in html
        assert 'id="team-options"' in html
        assert 'id="event-options"' in html


class TestPhotoContributeLink:
    """Ссылка «Дополнить сведения» на странице фото."""

    def _photo_url(self, photo):
        return reverse("photos:photo_detail", args=[photo.pk])

    def test_signed_in_user_sees_link_on_incomplete_photo(self, client, baseball):
        photo = _empty_photo(UserFactory(), baseball)
        client.force_login(UserFactory())

        html = client.get(self._photo_url(photo)).content.decode()

        assert _contribute_url(photo) in html
        assert "Дополнить сведения" in html

    def test_anonymous_does_not_see_link(self, client, baseball):
        photo = _empty_photo(UserFactory(), baseball)

        html = client.get(self._photo_url(photo)).content.decode()

        assert _contribute_url(photo) not in html

    def test_full_photo_offers_link_for_teams(self, client, baseball):
        """Полное фото зовёт дополнить сведения ради второй команды.

        Список «Чего не хватает» пуст, но блок команд на странице
        дополнения — единственный вход для того, кто знает вторую команду.
        """
        photo = PhotoFactory(
            sport=baseball,
            title="Финал",
            caption="Подача",
            year=1994,
            taken_date="1994-07-01",
            team=TeamFactory(sport=baseball),
            event=EventFactory(sport=baseball),
            source=SourceFactory(),
        )
        # Человек делает фото полным по правилу 6.3: без него блок
        # «Чего не хватает» законно просил бы отметить людей.
        PhotoPersonFactory(photo=photo, person=PersonFactory())
        client.force_login(UserFactory())

        html = client.get(self._photo_url(photo)).content.decode()

        assert _contribute_url(photo) in html
        assert "Дополнить сведения" in html
        assert "Знаете, кто здесь?" in html
        # Заголовок пустого списка не печатается: ссылка — не пропуск.
        assert "Чего не хватает" not in html

    def test_draft_has_no_link(self, client, baseball):
        """Свой черновик автор дополняет полной правкой, не этой ссылкой."""
        photo = PhotoFactory(sport=baseball, status=Status.DRAFT)
        client.force_login(photo.uploaded_by)

        html = client.get(self._photo_url(photo)).content.decode()

        assert _contribute_url(photo) not in html


class TestPhotoContributeScenario:
    """Сквозной сценарий 6.1: чужой человек дополняет пустые сведения."""

    def test_stranger_fills_empty_fields_and_leaves_history(self, client, baseball):
        """Загрузка → чужое дополнение → фото → история → повторный заход."""
        author = UserFactory(email="author@example.com")
        client.force_login(author)
        client.post(reverse("photos:photo_upload"), {"original": make_upload()})
        photo = Photo.objects.get()
        photo.publish()

        contributor = UserFactory(email="helper@example.com")
        team = TeamFactory(sport=baseball, status=Status.PUBLISHED)
        client.force_login(contributor)

        url = _contribute_url(photo)
        html = client.get(url).content.decode()
        assert 'name="year"' in html
        assert 'name="team_name"' in html
        assert 'name="caption"' in html

        response = client.post(
            url,
            {"year": 1994, "team_name": team.full_name, "caption": "Подача"},
            follow=True,
        )

        photo.refresh_from_db()
        assert photo.year == 1994
        assert photo.team_id == team.pk
        assert photo.caption == "Подача"
        assert photo.status == Status.PUBLISHED
        assert response.redirect_chain[-1][0] == reverse(
            "photos:photo_detail", args=[photo.pk]
        )
        detail = response.content.decode()
        assert "Подача" in detail
        assert team.name in detail

        # Автор видит, кто именно дополнил сведения.
        assert photo.history.first().history_user == contributor

        html = client.get(url).content.decode()
        for name in ("year", "caption"):
            assert f'name="{name}"' not in html
        # Блок команд остаётся и у полного фото: вторую команду на снимке
        # знает не только автор. Поле данных основной команды закрыто,
        # поэтому у поля блока свой id.
        assert 'id="id_team_extra_name"' in html
        # Текста у фото по-прежнему нет: подпись закрыта, но заголовка
        # в форме не существует вовсе.
        assert 'name="title"' not in html

    def test_forged_post_after_contribution_keeps_value(self, client, baseball):
        """Повторный POST с заполненным полем не меняет чужой вклад."""
        photo = _empty_photo(UserFactory(), baseball, year=1994, caption="Подача")
        client.force_login(UserFactory())

        client.post(_contribute_url(photo), {"year": 1995, "caption": "Чужой"})

        photo.refresh_from_db()
        assert photo.year == 1994
        assert photo.caption == "Подача"


class TestContributeClosesCorrection:
    """Дополнение сведений снимает уточнение, ради которого пришли."""

    def test_contributor_closes_open_correction(self, client, baseball):
        photo = _empty_photo(UserFactory(), baseball)
        report = _correction(photo)
        client.force_login(UserFactory())

        client.post(_contribute_url(photo), {"caption": "Финал"})

        report.refresh_from_db()
        assert report.status == ReportStatus.RESOLVED
        assert report.resolution == "Сведения исправлены"

    def test_copyright_report_stays_open(self, client, baseball):
        """Нарушение прав вкладом в сведения не решается."""
        photo = _empty_photo(UserFactory(), baseball)
        report = _correction(photo, reason=ReportReason.COPYRIGHT)
        client.force_login(UserFactory())

        client.post(_contribute_url(photo), {"caption": "Финал"})

        report.refresh_from_db()
        assert report.status == ReportStatus.NEW


class TestContributePeople:
    """Блок «Люди на фото» на странице дополнения (6.2)."""

    def _marked_photo(self, sport, **kwargs):
        photo = _empty_photo(UserFactory(), sport, **kwargs)
        person = PersonFactory(status=Status.PUBLISHED)
        PhotoPersonFactory(photo=photo, person=person)
        return photo, person

    def test_people_block_is_visible_to_signed_in_user(self, client, baseball):
        photo = _empty_photo(UserFactory(), baseball)
        client.force_login(UserFactory())

        html = client.get(_contribute_url(photo)).content.decode()

        assert 'id="photo-people"' in html
        assert "Люди на фото" in html
        assert 'name="person_name"' in html
        assert 'id="person-options"' in html

    def test_full_photo_hides_data_form_but_keeps_people(self, client, baseball):
        """«Никто не отмечен» — тоже неполнота, правило полей её не видит."""
        photo = PhotoFactory(
            sport=baseball,
            title="Финал",
            caption="Подача",
            year=1994,
            taken_date="1994-07-01",
            team=TeamFactory(sport=baseball),
            event=EventFactory(sport=baseball),
            source=SourceFactory(),
        )
        client.force_login(UserFactory())

        html = client.get(_contribute_url(photo)).content.decode()

        assert '<form class="photo-details__form"' not in html
        assert 'id="photo-people"' in html
        assert 'name="person_name"' in html

    def test_draft_person_explains_who_publishes(self, client, baseball):
        """На странице дополнения тоже видно, что черновик ждёт модератора."""
        photo = _empty_photo(UserFactory(), baseball)
        person = PersonFactory(status=Status.DRAFT)
        PhotoPersonFactory(photo=photo, person=person)
        client.force_login(UserFactory())

        html = client.get(_contribute_url(photo)).content.decode()

        assert "Черновик человека публикует модератор" in html

    def test_people_forms_return_to_contribute(self, client, baseball):
        photo, person = self._marked_photo(baseball)
        client.force_login(photo.uploaded_by)

        html = client.get(_contribute_url(photo)).content.decode()

        assert f'name="next" value="{_contribute_url(photo)}"' in html
        assert 'name="return_page" value="contribute"' in html

    def test_regular_contributor_does_not_see_remove_button(self, client, baseball):
        """Снять может не каждый: у вкладчика кнопки нет."""
        photo, _person = self._marked_photo(baseball)
        client.force_login(UserFactory())

        html = client.get(_contribute_url(photo)).content.decode()

        assert "Снять" not in html

    def test_author_sees_remove_button(self, client, baseball):
        photo, _person = self._marked_photo(baseball)
        client.force_login(photo.uploaded_by)

        html = client.get(_contribute_url(photo)).content.decode()

        assert "Снять" in html

    def test_moderator_sees_remove_button(self, client, baseball):
        photo, _person = self._marked_photo(baseball)
        client.force_login(ModeratorFactory(moderated_sports=[baseball]))

        html = client.get(_contribute_url(photo)).content.decode()

        assert "Снять" in html

    def test_trusted_author_sees_remove_button(self, client, baseball):
        photo, _person = self._marked_photo(baseball)
        client.force_login(UserFactory(is_trusted=True))

        html = client.get(_contribute_url(photo)).content.decode()

        assert "Снять" in html

    def test_contributor_marks_person_from_contribute_page(self, client, baseball):
        """Отметка с дополнения возвращает туда же и сразу видна."""
        photo = _empty_photo(UserFactory(), baseball)
        person = PersonFactory(
            first_name="Сергей", last_name="Иванов", status=Status.PUBLISHED
        )
        contributor = UserFactory()
        client.force_login(contributor)
        url = _contribute_url(photo)

        response = client.post(
            reverse("photos:photo_person_add", args=[photo.pk]),
            {
                "person_name": person.full_name,
                "role": "player",
                "next": url,
                "return_page": "contribute",
            },
        )

        assert response.status_code == 302
        assert response["Location"] == url
        link = PhotoPerson.objects.get(photo=photo, person=person)
        assert link.added_by == contributor
        assert person.public_name in client.get(url).content.decode()


class TestContributeTeamsBlock:
    """Блок «Команды на фото» на странице дополнения.

    Основная команда дополняется полем данных, а вторая — этим блоком.
    Добавлять может любой вошедший, снимать и менять основную — только
    по праву (`can_change_teams`).
    """

    def test_block_shows_add_form_for_signed_in_user(self, client, baseball):
        photo = _empty_photo(UserFactory(), baseball)
        client.force_login(UserFactory())

        html = client.get(_contribute_url(photo)).content.decode()

        assert 'id="photo-teams"' in html
        assert 'id="id_team_extra_name"' in html
        assert 'id="photo-team-options"' in html

    def test_limit_replaces_form_with_note(self, client, baseball):
        photo = _empty_photo(UserFactory(), baseball, team=TeamFactory(sport=baseball))
        for _ in range(3):
            PhotoTeam.objects.create(photo=photo, team=TeamFactory(sport=baseball))
        client.force_login(UserFactory())

        html = client.get(_contribute_url(photo)).content.decode()

        assert "не больше 4 команд" in html
        assert 'id="photo-team-options"' not in html

    def test_unresolved_name_offers_creation(self, client, baseball):
        """Ошибка экранируется, поэтому выход стоит рядом ссылкой."""
        photo = _empty_photo(UserFactory(), baseball)
        client.force_login(UserFactory())

        response = client.post(
            reverse("photos:photo_team_add", args=[photo.pk]),
            {
                "team_name": "Неизвестные",
                "next": _contribute_url(photo),
                "return_page": "contribute",
            },
        )

        assert response.status_code == 400
        html = response.content.decode()
        assert "Создать команду" in html
        assert "Неизвестные" in html
        assert not PhotoTeam.objects.filter(photo=photo).exists()
