"""Тесты галереи и страницы фото.

Проверяем поведение, а не вёрстку: кто видит фото, как работает
пагинация, растут ли просмотры. Разметка меняется чаще, чем смысл страницы.
"""

from urllib.parse import quote

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from apps.catalog.models import NameVisibility
from apps.core.models import Status
from apps.core.shortcuts import PHOTO_PAGE_SIZE, visible_photos, with_people_flag
from apps.photos.models import Photo, PhotoPerson, PhotoTeam
from tests.factories import PhotoFactory, SourceFactory, TeamFactory
from tests.utils import make_image_file

pytestmark = pytest.mark.django_db


class TestPhotoAbsoluteUrl:
    def test_points_to_photo_detail(self, photo):
        assert photo.get_absolute_url() == reverse(
            "photos:photo_detail", args=[photo.pk]
        )


class TestPhotoDetail:
    def test_opens_anonymously(self, client, photo):
        response = client.get(photo.get_absolute_url())

        assert response.status_code == 200

    def test_shows_caption_and_year(self, client, photo):
        """У фото один публичный текст: подпись важнее старого заголовка."""
        photo.caption = "Финал первенства"
        photo.year = 1994
        photo.save()

        html = client.get(photo.get_absolute_url()).content.decode()

        assert "Финал первенства" in html
        assert photo.title not in html
        assert "1994" in html

    def test_title_is_shown_when_caption_is_empty(self, client, photo):
        """Старое фото с текстом в заголовке не теряет описание."""
        photo.caption = ""
        photo.save()

        html = client.get(photo.get_absolute_url()).content.decode()

        assert photo.title in html

    def test_shows_source_and_people(self, client, photo, person):
        source = SourceFactory(publication="Советский спорт")
        photo.source = source
        photo.save()
        PhotoPerson.objects.create(photo=photo, person=person, role="coach")

        html = client.get(photo.get_absolute_url()).content.decode()

        assert "Советский спорт" in html
        assert person.public_name in html

    def test_photo_without_metadata_opens(self, client, baseball, user):
        minimal = Photo.objects.create(
            sport=baseball,
            original=make_image_file(),
            uploaded_by=user,
            rights_confirmed=True,
            status=Status.PUBLISHED,
        )

        response = client.get(minimal.get_absolute_url())

        assert response.status_code == 200

    def test_draft_is_404_for_anonymous(self, client, photo):
        photo.status = Status.DRAFT
        photo.save()

        assert client.get(photo.get_absolute_url()).status_code == 404

    def test_draft_is_404_for_stranger(self, client, photo, other_user):
        photo.status = Status.DRAFT
        photo.save()
        client.force_login(other_user)

        assert client.get(photo.get_absolute_url()).status_code == 404

    def test_draft_is_shown_to_uploader(self, client, photo, user):
        photo.status = Status.DRAFT
        photo.save()
        client.force_login(user)

        assert client.get(photo.get_absolute_url()).status_code == 200

    def test_draft_is_shown_to_moderator(self, client, photo, moderator):
        photo.status = Status.DRAFT
        photo.save()
        client.force_login(moderator)

        assert client.get(photo.get_absolute_url()).status_code == 200

    def test_photo_without_rights_opens_anonymously(self, client, photo):
        """Исторический флаг видимость не меняет: фото опубликовано."""
        photo.rights_confirmed = False
        photo.save()

        assert client.get(photo.get_absolute_url()).status_code == 200

    def test_photo_without_display_shows_placeholder(self, client, photo):
        """Фото без `display` не падает: превью нет — картинка-заглушка."""
        photo.display.delete(save=True)

        response = client.get(photo.get_absolute_url())
        html = response.content.decode()

        assert response.status_code == 200
        assert "og-default.png" in html
        assert "photos/original/" not in html

    def test_deleted_is_404_for_uploader(self, client, photo, user):
        photo.soft_delete()
        client.force_login(user)

        assert client.get(photo.get_absolute_url()).status_code == 404

    def test_unknown_photo_is_404(self, client):
        url = reverse("photos:photo_detail", args=[99999])

        assert client.get(url).status_code == 404

    def test_rejects_post(self, client, photo):
        assert client.post(photo.get_absolute_url()).status_code == 405

    def test_breadcrumbs_include_year(self, client, photo):
        photo.year = 1994
        photo.save()

        html = client.get(photo.get_absolute_url()).content.decode()

        assert reverse("core:year_detail", args=[1994]) in html

    def test_hidden_person_name_is_not_shown(self, client, photo, person):
        person.last_name = "Секретная"
        person.name_visibility = NameVisibility.HIDDEN
        person.save()
        PhotoPerson.objects.create(photo=photo, person=person)

        html = client.get(photo.get_absolute_url()).content.decode()

        assert "Секретная" not in html

    def test_published_person_name_links_to_person_page(self, client, photo, person):
        person.publish()
        PhotoPerson.objects.create(photo=photo, person=person)

        html = client.get(photo.get_absolute_url()).content.decode()

        assert person.get_absolute_url() in html

    def test_draft_person_name_is_shown_without_link(self, client, photo, person):
        """Имя черновика на фото уже показано: ссылки на страницу нет."""
        PhotoPerson.objects.create(photo=photo, person=person)

        html = client.get(photo.get_absolute_url()).content.decode()

        assert person.public_name in html
        assert person.get_absolute_url() not in html


class TestPhotoViewsCounter:
    def test_views_grow_by_one_per_open(self, client, photo):
        client.get(photo.get_absolute_url())
        client.get(photo.get_absolute_url())

        photo.refresh_from_db()
        assert photo.views_count == 2

    def test_views_do_not_create_history_records(self, client, photo):
        before = photo.history.count()

        client.get(photo.get_absolute_url())

        assert photo.history.count() == before

    def test_views_are_shown_on_the_page(self, client, photo):
        photo.views_count = 7
        photo.save()

        html = client.get(photo.get_absolute_url()).content.decode()

        assert "8" in html


class TestGalleryOnPages:
    """Галерея на страницах: сетка и постраничная навигация."""

    def test_home_uses_gallery_component(self, client, photo):
        html = client.get(reverse("core:home")).content.decode()

        assert 'id="photo-grid"' in html

    def test_home_cards_link_to_photo(self, client, photo):
        html = client.get(reverse("core:home")).content.decode()

        assert photo.get_absolute_url() in html

    def test_home_has_no_pagination_for_single_page(self, client, photo):
        html = client.get(reverse("core:home")).content.decode()

        assert "Постраничная навигация" not in html

    def test_home_has_pagination_for_many_photos(self, client):
        for _ in range(PHOTO_PAGE_SIZE + 1):
            PhotoFactory()

        html = client.get(reverse("core:home")).content.decode()

        assert "Постраничная навигация" in html
        assert 'href="?page=2"' in html

    def test_home_second_page_shows_remaining_photos(self, client):
        for _ in range(PHOTO_PAGE_SIZE + 1):
            PhotoFactory()

        response = client.get(reverse("core:home"), {"page": 2})

        assert len(response.context["latest_photos"]) == 1

    def test_year_page_uses_gallery_component(self, client):
        PhotoFactory(year=1994)

        html = client.get(reverse("core:year_detail", args=[1994])).content.decode()

        assert 'id="photo-grid"' in html

    def test_year_page_cards_link_to_photo(self, client):
        photo = PhotoFactory(year=1994)

        html = client.get(reverse("core:year_detail", args=[1994])).content.decode()

        assert photo.get_absolute_url() in html

    def test_year_page_has_pagination(self, client):
        for _ in range(PHOTO_PAGE_SIZE + 1):
            PhotoFactory(year=1994)

        html = client.get(reverse("core:year_detail", args=[1994])).content.decode()

        assert "Постраничная навигация" in html
        assert 'href="?page=2"' in html

    def test_year_page_keeps_page_obj_in_context(self, client):
        PhotoFactory(year=1994)

        response = client.get(reverse("core:year_detail", args=[1994]))

        assert response.context["page_obj"].paginator.count == 1

    def test_year_page_shows_single_page_of_photos(self, client):
        for _ in range(PHOTO_PAGE_SIZE + 1):
            PhotoFactory(year=1994)

        html = client.get(reverse("core:year_detail", args=[1994])).content.decode()

        assert html.count('class="photo-card"') == PHOTO_PAGE_SIZE

    def test_second_page_opens_as_plain_page(self, client):
        for _ in range(PHOTO_PAGE_SIZE + 1):
            PhotoFactory(year=1994)

        response = client.get(reverse("core:year_detail", args=[1994]), {"page": 2})
        html = response.content.decode()

        assert response.status_code == 200
        assert html.count('class="photo-card"') == 1

    def test_team_page_paginates(self, client, team):
        team.publish()
        for _ in range(PHOTO_PAGE_SIZE + 1):
            PhotoFactory(team=team)

        html = client.get(
            reverse("catalog:team_detail", args=[team.slug])
        ).content.decode()

        assert "Постраничная навигация" in html
        assert 'href="?page=2"' in html

    def test_event_page_paginates(self, client, event):
        event.publish()
        for _ in range(PHOTO_PAGE_SIZE + 1):
            PhotoFactory(event=event)

        html = client.get(
            reverse("catalog:event_detail", args=[event.slug])
        ).content.decode()

        assert "Постраничная навигация" in html
        assert 'href="?page=2"' in html

    def test_person_page_paginates(self, client, person):
        person.publish()
        for _ in range(PHOTO_PAGE_SIZE + 1):
            photo = PhotoFactory()
            PhotoPerson.objects.create(photo=photo, person=person)

        html = client.get(
            reverse("catalog:person_detail", args=[person.slug])
        ).content.decode()

        assert "Постраничная навигация" in html
        assert 'href="?page=2"' in html

    def test_identify_page_keeps_team_filter_in_pagination(self, client, team):
        for _ in range(PHOTO_PAGE_SIZE + 1):
            PhotoFactory(team=team, title="", caption="")

        html = client.get(
            reverse("photos:identify"), {"team": team.slug}
        ).content.decode()

        assert "Постраничная навигация" in html
        assert f"team={quote(team.slug)}" in html


class TestExtraTeamCards:
    """Команды на карточке и в галерее (подэтап 6.9)."""

    def test_card_prints_teams_summary(self, client, baseball):
        primary = TeamFactory(sport=baseball, name="Соколы")
        extra = TeamFactory(sport=baseball, name="Акулы")
        photo = PhotoFactory(sport=baseball, team=primary, caption="Финал")
        PhotoTeam.objects.create(photo=photo, team=extra)

        html = client.get(reverse("core:home")).content.decode()

        assert "Соколы, ещё 1" in html

    def test_card_is_not_duplicated(self, client, baseball):
        """Команда и основная, и дополнительная: одна карточка."""
        team = TeamFactory(sport=baseball, name="Соколы")
        photo = PhotoFactory(sport=baseball, team=team, caption="Финал")
        PhotoTeam.objects.create(photo=photo, team=team)

        html = client.get(reverse("core:home")).content.decode()

        assert html.count('class="photo-card"') == 1

    def test_query_count_does_not_grow_with_cards(self, baseball):
        """Команды предвыбраны: число запросов не зависит от числа карточек."""

        def count_queries():
            # Как на страницах с карточками: связи карточки предвыбраны.
            queryset = with_people_flag(visible_photos()).select_related(
                "team", "event"
            )
            with CaptureQueriesContext(connection) as captured:
                summaries = [photo.teams_summary for photo in queryset]
            assert summaries
            return len(captured)

        photo = PhotoFactory(sport=baseball, team=TeamFactory(sport=baseball))
        PhotoTeam.objects.create(photo=photo, team=TeamFactory(sport=baseball))
        one_card = count_queries()

        for _ in range(4):
            other = PhotoFactory(sport=baseball, team=TeamFactory(sport=baseball))
            PhotoTeam.objects.create(photo=other, team=TeamFactory(sport=baseball))

        assert count_queries() == one_card
