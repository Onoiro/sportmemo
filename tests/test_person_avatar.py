"""Тесты рамки портрета: функции кропа, сервис, права, страница и цикл.

Рамка портрета — отдельная квадратная вырезка из `display` главного фото
для витрины карточки. Проверяем правило «пусто = центр», приведение
прямоугольника к квадрату, права (доверенный не трогает карточку
с живым владельцем), страницу `/people/<slug>/avatar/` и пересчёт превью
при смене фото, слияниях и переобработке.
"""

import io
import json
from unittest.mock import patch

import pytest
from django.core.management import call_command
from django.urls import reverse
from PIL import Image

from apps.accounts.services import anonymize_user
from apps.catalog.avatars import (
    build_avatar_preview,
    refresh_avatars_for_photo,
    reset_avatar_crop,
    save_avatar_crop,
    set_avatar_photo,
)
from apps.catalog.person_list import card_images
from apps.catalog.person_rules import (
    can_contribute_person,
    can_edit_person,
    can_set_avatar,
)
from apps.core.models import Status
from apps.photos.processing import (
    AVATAR_PREVIEW_SIZE,
    apply_avatar_crop,
    center_square_crop,
    encode_avatar_preview,
    normalize_avatar_crop,
)
from apps.photos.services import process_photo
from tests.factories import (
    ModeratorFactory,
    PersonFactory,
    PhotoFactory,
    PhotoPersonFactory,
    UserFactory,
)
from tests.utils import make_image_file

pytestmark = pytest.mark.django_db


def make_person(user, **overrides):
    overrides.setdefault("status", Status.PUBLISHED)
    return PersonFactory(created_by=user, **overrides)


def make_owner(person):
    owner = UserFactory()
    owner.person = person
    owner.save(update_fields=["person"])
    return owner


def square_crop(x=0, y=0, width=200, height=200):
    return {
        "version": 1,
        "x": x,
        "y": y,
        "width": width,
        "height": height,
        "rotate": 0,
    }


def preview_size(person):
    with person.avatar_preview.storage.open(person.avatar_preview.name, "rb") as fh:
        with Image.open(fh) as image:
            image.load()
            return image.size


class TestAvatarCropFunctions:
    def test_empty_crop_means_center(self):
        image = Image.new("RGB", (400, 300), "red")

        result = apply_avatar_crop(image, {})

        assert result.size == (300, 300)

    def test_center_square_for_wide_and_tall_frames(self):
        wide = center_square_crop((400, 300))
        tall = center_square_crop((300, 400))

        assert (wide["width"], wide["height"]) == (300, 300)
        assert (wide["x"], wide["y"]) == (50, 0)
        assert (tall["x"], tall["y"]) == (0, 50)

    def test_too_small_frame_has_no_crop(self):
        assert center_square_crop((80, 80)) == {}

    def test_rectangle_becomes_center_square(self):
        data = normalize_avatar_crop(
            square_crop(width=200, height=100), size=(200, 200)
        )

        assert (data["width"], data["height"]) == (100, 100)
        assert data["x"] == 50
        assert data["y"] == 0

    def test_garbage_crop_is_ignored(self):
        assert normalize_avatar_crop({}) == {}
        assert normalize_avatar_crop({"version": 99}) == {}
        assert normalize_avatar_crop("не словарь") == {}

    def test_custom_square_is_applied(self):
        image = Image.new("RGB", (400, 400), "red")
        image.paste(Image.new("RGB", (100, 100), "blue"), (250, 250))

        result = apply_avatar_crop(image, square_crop(x=250, y=250, width=100))

        assert result.size == (100, 100)
        assert result.getpixel((50, 50)) == (0, 0, 255)

    def test_preview_is_600_square_jpeg(self):
        data = encode_avatar_preview(Image.new("RGB", (120, 120), "red"))

        with Image.open(io.BytesIO(data)) as image:
            assert image.format == "JPEG"
            assert image.size == (AVATAR_PREVIEW_SIZE, AVATAR_PREVIEW_SIZE)
            assert image.getexif() == {}


class TestAvatarService:
    def test_preview_is_built_from_avatar(self, user, baseball):
        person = make_person(user)
        photo = PhotoFactory(sport=baseball)
        person.avatar = photo
        person.save(update_fields=["avatar", "updated_at"])

        assert build_avatar_preview(person) is person
        assert person.avatar_preview.name
        assert preview_size(person) == (600, 600)

    def test_no_avatar_gives_no_preview(self, user):
        person = make_person(user)

        assert build_avatar_preview(person) is None

    def test_photo_without_display_does_not_fail(self, user, baseball):
        person = make_person(user)
        photo = PhotoFactory(sport=baseball, display=None)
        person.avatar = photo
        person.save(update_fields=["avatar", "updated_at"])

        assert build_avatar_preview(person) is None

    def test_save_crop_pins_fallback_photo(self, user, baseball):
        person = make_person(user)
        photo = PhotoFactory(sport=baseball)
        PhotoPersonFactory(photo=photo, person=person)

        save_avatar_crop(person, photo, square_crop(x=10, y=10, width=100))

        person.refresh_from_db()
        assert person.avatar_id == photo.pk
        assert person.avatar_crop["x"] == 10
        assert person.avatar_preview.name

    def test_reset_returns_center_crop(self, user, baseball):
        person = make_person(user)
        photo = PhotoFactory(sport=baseball)
        PhotoPersonFactory(photo=photo, person=person)
        save_avatar_crop(person, photo, square_crop(x=10, y=10, width=100))

        reset_avatar_crop(person)

        person.refresh_from_db()
        assert person.avatar_crop == {}
        assert person.avatar_preview.name

    def test_set_avatar_photo_clears_crop(self, user, baseball):
        person = make_person(user)
        first = PhotoFactory(sport=baseball)
        second = PhotoFactory(sport=baseball)
        PhotoPersonFactory(photo=first, person=person)
        PhotoPersonFactory(photo=second, person=person)
        save_avatar_crop(person, first, square_crop(x=10, y=10, width=100))

        set_avatar_photo(person, second)

        person.refresh_from_db()
        assert person.avatar_id == second.pk
        assert person.avatar_crop == {}
        assert person.avatar_preview.name

    def test_refresh_updates_people_with_this_avatar(self, user, baseball):
        person = make_person(user)
        photo = PhotoFactory(sport=baseball)
        person.avatar = photo
        person.save(update_fields=["avatar", "updated_at"])

        assert refresh_avatars_for_photo(photo) == 1
        person.refresh_from_db()
        assert person.avatar_preview.name


class TestAvatarRights:
    def test_author_owner_and_moderator_can_set_avatar(self, user):
        author = UserFactory()
        person = make_person(author)
        owner = make_owner(person)

        assert can_set_avatar(author, person)
        assert can_set_avatar(owner, person)
        assert can_set_avatar(ModeratorFactory(), person)

    def test_trusted_sets_avatar_only_without_live_owner(self):
        trusted = UserFactory(is_trusted=True)
        free = make_person(UserFactory())
        owned = make_person(UserFactory())
        make_owner(owned)

        assert can_set_avatar(trusted, free)
        assert not can_set_avatar(trusted, owned)
        assert not can_edit_person(trusted, owned)
        assert can_contribute_person(trusted, owned)

    def test_trusted_sets_avatar_when_owner_anonymized(self):
        trusted = UserFactory(is_trusted=True)
        person = make_person(UserFactory())
        anonymize_user(make_owner(person))

        assert can_set_avatar(trusted, person)
        assert can_edit_person(trusted, person)

    def test_stranger_gets_404_and_guest_goes_to_login(
        self, client, user, other_user, baseball
    ):
        person = make_person(user)
        photo = PhotoFactory(sport=baseball)
        PhotoPersonFactory(photo=photo, person=person)
        url = reverse("catalog:person_avatar_crop", args=[person.slug])

        guest = client.get(url)
        assert guest.status_code == 302
        assert guest.url.startswith("/accounts/login/")

        client.force_login(other_user)
        assert client.get(url).status_code == 404

    def test_no_photos_gives_404(self, client, user):
        person = make_person(user)
        client.force_login(user)

        url = reverse("catalog:person_avatar_crop", args=[person.slug])

        assert client.get(url).status_code == 404


class TestAvatarCropView:
    def _setup(self, user, baseball, avatar=False):
        person = make_person(user)
        photo = PhotoFactory(sport=baseball)
        PhotoPersonFactory(photo=photo, person=person)
        if avatar:
            person.avatar = photo
            person.save(update_fields=["avatar", "updated_at"])
        return person, photo

    def test_get_shows_display_and_is_noindex(self, client, user, baseball):
        person, photo = self._setup(user, baseball, avatar=True)
        client.force_login(user)

        response = client.get(reverse("catalog:person_avatar_crop", args=[person.slug]))
        html = response.content.decode()

        assert response.status_code == 200
        assert photo.display.url in html
        assert "noindex" in html
        assert "no-cache" in response["Cache-Control"]

    def test_post_saves_crop(self, client, user, baseball):
        person, photo = self._setup(user, baseball, avatar=True)
        client.force_login(user)
        crop = square_crop(x=20, y=20, width=150)

        response = client.post(
            reverse("catalog:person_avatar_crop", args=[person.slug]),
            {"action": "save", "crop_data": json.dumps(crop)},
        )

        assert response.status_code == 302
        person.refresh_from_db()
        assert person.avatar_crop["x"] == 20
        assert person.avatar_preview.name

    def test_saving_on_fallback_pins_photo(self, client, user, baseball):
        person, photo = self._setup(user, baseball)
        client.force_login(user)

        response = client.post(
            reverse("catalog:person_avatar_crop", args=[person.slug]),
            {"action": "save", "crop_data": json.dumps(square_crop())},
        )

        assert response.status_code == 302
        person.refresh_from_db()
        assert person.avatar_id == photo.pk

    def test_reset_clears_crop(self, client, user, baseball):
        person, photo = self._setup(user, baseball)
        save_avatar_crop(person, photo, square_crop(x=10, y=10, width=100))
        client.force_login(user)

        response = client.post(
            reverse("catalog:person_avatar_crop", args=[person.slug]),
            {"action": "reset"},
        )

        assert response.status_code == 302
        person.refresh_from_db()
        assert person.avatar_crop == {}

    def test_garbage_json_is_center_not_error(self, client, user, baseball):
        person, _photo = self._setup(user, baseball, avatar=True)
        client.force_login(user)

        response = client.post(
            reverse("catalog:person_avatar_crop", args=[person.slug]),
            {"action": "save", "crop_data": "{не json"},
        )

        assert response.status_code == 302
        person.refresh_from_db()
        assert person.avatar_crop == {}

    def test_invalid_form_returns_400(self, client, user, baseball):
        person, _photo = self._setup(user, baseball, avatar=True)
        client.force_login(user)

        with patch("apps.catalog.views.AvatarCropForm.is_valid", return_value=False):
            response = client.post(
                reverse("catalog:person_avatar_crop", args=[person.slug]), {}
            )

        assert response.status_code == 400


class TestAvatarPhotoChoice:
    def _avatar_url(self, person):
        return reverse("catalog:person_avatar_crop", args=[person.slug])

    def _photo_with_person(self, person, baseball, **overrides):
        photo = PhotoFactory(sport=baseball, **overrides)
        PhotoPersonFactory(photo=photo, person=person)
        return photo

    def test_lists_visible_photos_with_thumbnails(self, client, user, baseball):
        person = make_person(user)
        first = self._photo_with_person(person, baseball)
        second = self._photo_with_person(person, baseball)
        client.force_login(user)

        response = client.get(self._avatar_url(person))
        html = response.content.decode()
        options = response.context["photo_options"]

        assert response.status_code == 200
        assert {o["photo"].pk for o in options} == {first.pk, second.pk}
        for photo in (first, second):
            assert photo.thumbnail.url in html
            # `display` отдаётся только кроперу текущего снимка.
            expected = 1 if photo.pk == response.context["photo"].pk else 0
            assert html.count(photo.display.url) == expected

    def test_current_photo_has_badge_and_no_set_form(self, client, user, baseball):
        person = make_person(user)
        current = self._photo_with_person(person, baseball)
        other = self._photo_with_person(person, baseball)
        person.avatar = current
        person.save(update_fields=["avatar", "updated_at"])
        client.force_login(user)

        response = client.get(self._avatar_url(person))
        html = response.content.decode()
        options = {o["photo"].pk: o for o in response.context["photo_options"]}

        assert options[current.pk]["is_current"] is True
        assert options[other.pk]["is_current"] is False
        assert "person-avatar-choose__badge" in html
        current_url = reverse(
            "catalog:person_avatar_set", args=[person.slug, current.pk]
        )
        other_url = reverse("catalog:person_avatar_set", args=[person.slug, other.pk])
        assert current_url not in html
        assert other_url in html

    def test_hidden_draft_deleted_merged_and_unmarked_excluded(
        self, client, user, baseball
    ):
        person = make_person(user)
        visible = self._photo_with_person(person, baseball)
        draft = self._photo_with_person(person, baseball, status=Status.DRAFT)
        hidden = self._photo_with_person(person, baseball, status=Status.HIDDEN)
        deleted = self._photo_with_person(person, baseball)
        deleted.soft_delete("модератор")
        canon = PhotoFactory(sport=baseball)
        merged = self._photo_with_person(person, baseball)
        merged.merge_into(canon)
        unmarked = PhotoFactory(sport=baseball)
        client.force_login(user)

        response = client.get(self._avatar_url(person))
        pks = {o["photo"].pk for o in response.context["photo_options"]}

        assert visible.pk in pks
        for excluded in (draft, hidden, deleted, merged, unmarked):
            assert excluded.pk not in pks

    def test_fallback_photo_is_marked_current(self, client, user, baseball):
        person = make_person(user)
        group = self._photo_with_person(person, baseball)
        PhotoPersonFactory(photo=group, person=PersonFactory())
        single = self._photo_with_person(person, baseball)
        client.force_login(user)

        response = client.get(self._avatar_url(person))
        options = {o["photo"].pk: o for o in response.context["photo_options"]}

        assert response.context["photo"].pk == single.pk
        assert options[single.pk]["is_current"] is True
        assert options[group.pk]["is_current"] is False

    def test_choosing_photo_sets_avatar_and_redirects_back(
        self, client, user, baseball
    ):
        person = make_person(user)
        first = self._photo_with_person(person, baseball)
        second = self._photo_with_person(person, baseball)
        save_avatar_crop(person, first, square_crop(x=10, y=10, width=100))
        client.force_login(user)
        avatar_url = self._avatar_url(person)

        response = client.post(
            reverse("catalog:person_avatar_set", args=[person.slug, second.pk]),
            {"next": avatar_url},
        )

        assert response.status_code == 302
        assert response["Location"] == avatar_url
        person.refresh_from_db()
        assert person.avatar_id == second.pk
        assert person.avatar_crop == {}
        assert person.avatar_preview.name

        page = client.get(avatar_url)
        html = page.content.decode()
        assert page.context["photo"].pk == second.pk
        assert second.display.url in html
        assert first.display.url not in html

    def test_choosing_unmarked_photo_is_rejected(self, client, user, baseball):
        person = make_person(user)
        first = self._photo_with_person(person, baseball)
        person.avatar = first
        person.save(update_fields=["avatar", "updated_at"])
        stranger_photo = PhotoFactory(sport=baseball)
        client.force_login(user)
        avatar_url = self._avatar_url(person)

        response = client.post(
            reverse(
                "catalog:person_avatar_set",
                args=[person.slug, stranger_photo.pk],
            ),
            {"next": avatar_url},
            follow=True,
        )

        person.refresh_from_db()
        assert person.avatar_id == first.pk
        assert "Человек не отмечен" in response.content.decode()

    def test_stranger_cannot_choose_photo(self, client, other_user, baseball):
        author = UserFactory()
        person = make_person(author)
        first = self._photo_with_person(person, baseball)
        second = self._photo_with_person(person, baseball)
        client.force_login(other_user)

        response = client.post(
            reverse("catalog:person_avatar_set", args=[person.slug, second.pk])
        )

        assert response.status_code == 404
        person.refresh_from_db()
        assert person.avatar_id != second.pk
        assert first.pk != second.pk


class TestPersonHeroFallback:
    def test_fallback_prefers_single_photo_over_newer_group(self, client, user):
        person = make_person(user)
        single = PhotoFactory()
        PhotoPersonFactory(photo=single, person=person)
        group = PhotoFactory()
        PhotoPersonFactory(photo=group, person=person)
        PhotoPersonFactory(photo=group, person=PersonFactory())

        response = client.get(person.get_absolute_url())

        assert response.context["hero_photo"] == single

    def test_avatar_preview_is_hero_and_og_image(self, client, user, baseball):
        person = make_person(user)
        photo = PhotoFactory(sport=baseball)
        PhotoPersonFactory(photo=photo, person=person)
        save_avatar_crop(person, photo, square_crop(x=10, y=10, width=100))
        person.refresh_from_db()

        response = client.get(person.get_absolute_url())
        html = response.content.decode()

        assert response.context["hero_image_url"] == person.avatar_preview.url
        assert person.avatar_preview.url in html

    def test_list_card_prefers_single_photo(self, user):
        person = make_person(user)
        single = PhotoFactory()
        PhotoPersonFactory(photo=single, person=person)
        group = PhotoFactory()
        PhotoPersonFactory(photo=group, person=person)
        PhotoPersonFactory(photo=group, person=PersonFactory())

        images = card_images([person])

        assert images[person.pk] == single.thumbnail.url


class TestAvatarLifecycle:
    def test_photo_merge_resets_crop_and_rebuilds_preview(self, user, baseball):
        person = make_person(user)
        canon = PhotoFactory(sport=baseball)
        source = PhotoFactory(sport=baseball)
        PhotoPersonFactory(photo=source, person=person)
        save_avatar_crop(person, source, square_crop(x=10, y=10, width=100))

        source.merge_into(canon)

        person.refresh_from_db()
        assert person.avatar_id == canon.pk
        assert person.avatar_crop == {}
        assert person.avatar_preview.name

    def test_person_merge_moves_crop_with_avatar(self, user, baseball):
        source = make_person(user)
        target = make_person(user)
        photo = PhotoFactory(sport=baseball)
        PhotoPersonFactory(photo=photo, person=source)
        save_avatar_crop(source, photo, square_crop(x=15, y=15, width=120))
        source.refresh_from_db()

        source.merge_into(target)

        target.refresh_from_db()
        assert target.avatar_id == photo.pk
        assert target.avatar_crop["x"] == 15
        assert target.avatar_preview.name

    def test_process_photo_rebuilds_avatar_preview(self, user, baseball):
        person = make_person(user)
        photo = PhotoFactory(sport=baseball, original=make_image_file(size=(400, 400)))
        person.avatar = photo
        person.avatar_crop = square_crop(x=10, y=10, width=100)
        person.save(update_fields=["avatar", "avatar_crop", "updated_at"])

        process_photo(photo)

        person.refresh_from_db()
        assert person.avatar_preview.name
        assert preview_size(person) == (600, 600)

    def test_command_builds_missing_preview(self, user, baseball):
        person = make_person(user)
        photo = PhotoFactory(sport=baseball)
        person.avatar = photo
        person.save(update_fields=["avatar", "updated_at"])
        stdout = io.StringIO()

        call_command("people_avatars", "--dry-run", stdout=stdout)
        person.refresh_from_db()
        assert not person.avatar_preview.name

        call_command("people_avatars", stdout=stdout)
        person.refresh_from_db()
        assert person.avatar_preview.name
        assert preview_size(person) == (600, 600)

    def test_command_rebuilds_all(self, user, baseball):
        person = make_person(user)
        photo = PhotoFactory(sport=baseball)
        person.avatar = photo
        person.save(update_fields=["avatar", "updated_at"])
        build_avatar_preview(person)
        person.save(update_fields=["avatar_preview", "updated_at"])
        old_name = person.avatar_preview.name

        call_command("people_avatars", "--all", stdout=io.StringIO())

        person.refresh_from_db()
        assert person.avatar_preview.name
        assert person.avatar_preview.name != old_name
