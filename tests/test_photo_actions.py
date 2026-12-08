"""Тесты действий на странице фото (подэтап 6.4).

Проверяется поведение, а не вызовы: статус в базе, история, письмо
в `mail.outbox`. `on_commit` в тестах сам не выполняется — тест обёрнут
в транзакцию, и колбэк дождался бы её конца уже после проверок. Поэтому
отправка оборачивается в `django_capture_on_commit_callbacks(execute=True)`.
"""

from urllib.parse import quote

import pytest
from django.core import mail
from django.core.exceptions import PermissionDenied
from django.test import Client, RequestFactory
from django.urls import reverse
from django.utils import timezone, translation
from django.utils.translation import gettext

from apps.comments.models import Comment
from apps.core.models import Status
from apps.moderation.queue import is_pending
from apps.moderation.services import publish_object, reject_object
from apps.photos.caption import caption_edit_base
from apps.photos.models import Photo, PhotoTeam, ProcessingStatus
from apps.photos.services import resubmit_photo
from apps.photos.share import share_links, share_text
from tests.factories import (
    CommentFactory,
    EventFactory,
    ModeratorFactory,
    PersonFactory,
    PhotoFactory,
    PhotoPersonFactory,
    TeamFactory,
    UserFactory,
)
from tests.utils import make_upload

pytestmark = pytest.mark.django_db

REASON = "Не указана команда"


def rejected_photo(author, **kwargs):
    """Отклонённое и обработанное фото: единственное, что можно вернуть."""
    data = {
        "uploaded_by": author,
        "status": Status.REJECTED,
        "processing_status": ProcessingStatus.PROCESSED,
        "moderated_at": timezone.now(),
        "moderation_reason": REASON,
    }
    data.update(kwargs)
    return PhotoFactory(**data)


def test_resubmit_returns_photo_to_draft(baseball):
    author = UserFactory()
    moderator = ModeratorFactory()
    photo = rejected_photo(author, sport=baseball, moderated_by=moderator)
    history_before = photo.history.count()

    assert resubmit_photo(photo, author) is True

    photo.refresh_from_db()
    assert photo.status == Status.DRAFT
    assert photo.moderated_by is None
    assert photo.moderated_at is None
    assert photo.moderation_reason == ""
    assert photo.history.count() == history_before + 1


@pytest.mark.parametrize(
    "status",
    [Status.PUBLISHED, Status.DRAFT, Status.HIDDEN],
)
def test_resubmit_refuses_other_statuses(baseball, status):
    author = UserFactory()
    photo = PhotoFactory(
        uploaded_by=author,
        sport=baseball,
        status=status,
        processing_status=ProcessingStatus.PROCESSED,
    )

    assert resubmit_photo(photo, author) is False

    photo.refresh_from_db()
    assert photo.status == status


def test_resubmit_refuses_unprocessed_photo(baseball):
    author = UserFactory()
    photo = rejected_photo(
        author, sport=baseball, processing_status=ProcessingStatus.FAILED
    )

    assert resubmit_photo(photo, author) is False

    photo.refresh_from_db()
    assert photo.status == Status.REJECTED
    assert photo.moderation_reason == REASON


def test_resubmit_refuses_deleted_photo(baseball):
    author = UserFactory()
    photo = rejected_photo(author, sport=baseball, deleted_at=timezone.now())

    assert resubmit_photo(photo, author) is False

    photo.refresh_from_db()
    assert photo.status == Status.REJECTED


def test_resubmit_denies_stranger(baseball):
    author = UserFactory()
    stranger = UserFactory()
    photo = rejected_photo(author, sport=baseball)

    with pytest.raises(PermissionDenied):
        resubmit_photo(photo, stranger)

    photo.refresh_from_db()
    assert photo.status == Status.REJECTED


def test_resubmit_allows_moderator_of_sport(baseball):
    author = UserFactory()
    moderator = ModeratorFactory()
    photo = rejected_photo(author, sport=baseball)

    assert resubmit_photo(photo, moderator) is True

    photo.refresh_from_db()
    assert photo.status == Status.DRAFT


def test_resubmit_emails_moderators(baseball, django_capture_on_commit_callbacks):
    author = UserFactory()
    moderator = ModeratorFactory()
    photo = rejected_photo(author, sport=baseball)

    with translation.override("ru"):
        with django_capture_on_commit_callbacks(execute=True):
            assert resubmit_photo(photo, author) is True

    assert len(mail.outbox) == 1
    message = mail.outbox[0]
    assert message.to == [moderator.email]
    assert "доработал отклонённое фото" in message.body
    # Без запроса домен берётся из sites: ссылка абсолютная и на проде,
    # и в фоновой задаче.
    assert f"https://sportmemo.ru{photo.get_absolute_url()}" in message.body
    assert "https://sportmemo.ru/moderation/queue/" in message.body


def test_resubmit_without_moderators_sends_nothing(
    baseball, django_capture_on_commit_callbacks
):
    author = UserFactory()
    photo = rejected_photo(author, sport=baseball)

    with django_capture_on_commit_callbacks(execute=True):
        assert resubmit_photo(photo, author) is True

    assert mail.outbox == []
    photo.refresh_from_db()
    assert photo.status == Status.DRAFT


class TestResubmitView:
    """Маршрут повторной отправки: право, возврат и сообщения."""

    def test_author_resubmits_and_returns_to_photo(self, client, baseball):
        author = UserFactory()
        photo = rejected_photo(author, sport=baseball)
        client.force_login(author)

        response = client.post(
            reverse("photos:photo_resubmit", args=[photo.pk]),
            {"next": photo.get_absolute_url()},
        )

        assert response.status_code == 302
        assert response["Location"] == photo.get_absolute_url()
        photo.refresh_from_db()
        assert photo.status == Status.DRAFT
        assert photo.moderation_reason == ""

    def test_author_sees_success_message(self, client, baseball):
        author = UserFactory()
        photo = rejected_photo(author, sport=baseball)
        client.force_login(author)

        response = client.post(
            reverse("photos:photo_resubmit", args=[photo.pk]), follow=True
        )

        assert "Фото отправлено на проверку." in response.content.decode()

    def test_letter_links_use_request_host(
        self, client, baseball, django_capture_on_commit_callbacks
    ):
        """Ссылка из письма ведёт на тот хост, с которого автор работал."""
        author = UserFactory()
        ModeratorFactory(moderated_sports=[baseball])
        photo = rejected_photo(author, sport=baseball)
        client.force_login(author)

        with django_capture_on_commit_callbacks(execute=True):
            client.post(reverse("photos:photo_resubmit", args=[photo.pk]))

        body = mail.outbox[0].body
        assert f"http://testserver{photo.get_absolute_url()}" in body
        assert "http://testserver/moderation/queue/" in body

    def test_second_post_says_photo_is_not_waiting(self, client, baseball):
        author = UserFactory()
        photo = rejected_photo(author, sport=baseball)
        client.force_login(author)
        url = reverse("photos:photo_resubmit", args=[photo.pk])

        client.post(url)
        response = client.post(url, follow=True)

        photo.refresh_from_db()
        assert photo.status == Status.DRAFT
        assert "Фото уже не ждёт повторной проверки." in response.content.decode()

    def test_stranger_gets_404(self, client, baseball):
        author = UserFactory()
        photo = rejected_photo(author, sport=baseball)
        client.force_login(UserFactory())

        response = client.post(reverse("photos:photo_resubmit", args=[photo.pk]))

        assert response.status_code == 404
        photo.refresh_from_db()
        assert photo.status == Status.REJECTED

    def test_foreign_draft_is_not_revealed(self, client, baseball):
        """Чужой черновик отдаёт 404, а не 403: его существование скрыто."""
        author = UserFactory()
        photo = PhotoFactory(uploaded_by=author, sport=baseball, status=Status.DRAFT)
        client.force_login(UserFactory())

        response = client.post(reverse("photos:photo_resubmit", args=[photo.pk]))

        assert response.status_code == 404

    def test_anonymous_is_sent_to_login_with_photo_page(self, client, baseball):
        photo = rejected_photo(UserFactory(), sport=baseball)
        detail_url = photo.get_absolute_url()

        response = client.post(
            reverse("photos:photo_resubmit", args=[photo.pk]),
            {"next": detail_url},
        )

        assert response.status_code == 302
        assert response["Location"] == f"/accounts/login/?next={detail_url}"

    def test_get_is_not_allowed(self, client, baseball):
        author = UserFactory()
        photo = rejected_photo(author, sport=baseball)
        client.force_login(author)

        response = client.get(reverse("photos:photo_resubmit", args=[photo.pk]))

        assert response.status_code == 405

    def test_anonymous_get_is_not_allowed(self, client, baseball):
        photo = rejected_photo(UserFactory(), sport=baseball)

        response = client.get(reverse("photos:photo_resubmit", args=[photo.pk]))

        assert response.status_code == 405


class TestPhotoDetailActions:
    """Кнопки «Редактировать» и «Отправить на проверку» на странице фото."""

    def test_author_sees_edit_link(self, client, baseball):
        author = UserFactory()
        photo = PhotoFactory(
            uploaded_by=author,
            sport=baseball,
            status=Status.PUBLISHED,
            processing_status=ProcessingStatus.PROCESSED,
        )
        client.force_login(author)

        page = client.get(photo.get_absolute_url()).content.decode()

        assert reverse("photos:photo_edit", args=[photo.pk]) in page
        assert "Редактировать" in page

    def test_moderator_sees_edit_link(self, client, baseball):
        photo = PhotoFactory(
            uploaded_by=UserFactory(),
            sport=baseball,
            status=Status.PUBLISHED,
            processing_status=ProcessingStatus.PROCESSED,
        )
        client.force_login(ModeratorFactory())

        page = client.get(photo.get_absolute_url()).content.decode()

        assert reverse("photos:photo_edit", args=[photo.pk]) in page

    def test_stranger_does_not_see_edit_link(self, client, baseball):
        photo = PhotoFactory(
            uploaded_by=UserFactory(),
            sport=baseball,
            status=Status.PUBLISHED,
            processing_status=ProcessingStatus.PROCESSED,
        )
        client.force_login(UserFactory())

        page = client.get(photo.get_absolute_url()).content.decode()

        assert "Редактировать" not in page
        assert reverse("photos:photo_edit", args=[photo.pk]) not in page

    def test_anonymous_does_not_see_edit_link(self, client, baseball):
        photo = PhotoFactory(
            uploaded_by=UserFactory(),
            sport=baseball,
            status=Status.PUBLISHED,
            processing_status=ProcessingStatus.PROCESSED,
        )

        page = client.get(photo.get_absolute_url()).content.decode()

        assert "Редактировать" not in page

    def test_resubmit_button_on_rejected_processed_photo(self, client, baseball):
        author = UserFactory()
        photo = rejected_photo(author, sport=baseball)
        client.force_login(author)

        page = client.get(photo.get_absolute_url()).content.decode()

        assert "Отправить на проверку" in page
        assert reverse("photos:photo_resubmit", args=[photo.pk]) in page
        assert "csrfmiddlewaretoken" in page
        assert 'name="next"' in page

    def test_no_resubmit_button_on_published_photo(self, client, baseball):
        author = UserFactory()
        photo = PhotoFactory(
            uploaded_by=author,
            sport=baseball,
            status=Status.PUBLISHED,
            processing_status=ProcessingStatus.PROCESSED,
        )
        client.force_login(author)

        page = client.get(photo.get_absolute_url()).content.decode()

        assert "Редактировать" in page
        assert "Отправить на проверку" not in page

    def test_no_resubmit_button_on_draft(self, client, baseball):
        author = UserFactory()
        photo = PhotoFactory(
            uploaded_by=author,
            sport=baseball,
            status=Status.DRAFT,
            processing_status=ProcessingStatus.PROCESSED,
        )
        client.force_login(author)

        page = client.get(photo.get_absolute_url()).content.decode()

        assert "Редактировать" in page
        assert "Отправить на проверку" not in page

    def test_no_resubmit_button_when_processing_failed(self, client, baseball):
        author = UserFactory()
        photo = rejected_photo(
            author, sport=baseball, processing_status=ProcessingStatus.FAILED
        )
        client.force_login(author)

        page = client.get(photo.get_absolute_url()).content.decode()

        assert "Отправить на проверку" not in page


class TestShareBlock:
    """Блок «Поделиться»: только публичное фото, три сети."""

    def test_public_photo_has_three_share_links(self, client, baseball):
        photo = PhotoFactory(
            uploaded_by=UserFactory(),
            sport=baseball,
            status=Status.PUBLISHED,
        )

        page = client.get(photo.get_absolute_url()).content.decode()

        assert "Поделиться" in page
        assert "t.me/share/url" in page
        assert "wa.me/?text=" in page
        assert "vk.com/share.php" in page

    def test_share_urls_carry_absolute_url_and_text(self, client, baseball):
        photo = PhotoFactory(
            uploaded_by=UserFactory(),
            sport=baseball,
            status=Status.PUBLISHED,
        )

        page = client.get(photo.get_absolute_url()).content.decode()

        absolute = f"http://testserver{photo.get_absolute_url()}"
        assert quote(absolute, safe="") in page
        assert quote(share_text(), safe="") in page

    def test_draft_has_no_share_block(self, client, baseball):
        author = UserFactory()
        photo = PhotoFactory(
            uploaded_by=author,
            sport=baseball,
            status=Status.DRAFT,
        )
        client.force_login(author)

        page = client.get(photo.get_absolute_url()).content.decode()

        assert "Поделиться" not in page
        assert "t.me/share/url" not in page

    def test_share_links_open_in_new_tab_without_follow(self, client, baseball):
        photo = PhotoFactory(
            uploaded_by=UserFactory(),
            sport=baseball,
            status=Status.PUBLISHED,
        )

        page = client.get(photo.get_absolute_url()).content.decode()

        assert 'target="_blank" rel="nofollow noopener"' in page

    def test_share_text_is_translated(self, baseball):
        # Текст приглашения идёт через gettext: строка в адресе — результат
        # перевода, а не литерал из кода.
        assert share_text() == gettext(
            "Узнаёте кого-то на фото? Помогите опознать в архиве SportMemo."
        )

    def test_share_links_are_empty_for_draft(self, baseball):
        request = RequestFactory().get("/")
        photo = PhotoFactory(
            uploaded_by=UserFactory(),
            sport=baseball,
            status=Status.DRAFT,
        )

        assert share_links(request, photo) == ()


def _edit_page(client, photo, from_comment=None):
    url = reverse("photos:photo_edit", args=[photo.pk])
    if from_comment is not None:
        url += f"?from_comment={from_comment}"
    return client.get(url).content.decode()


class TestCaptionFromComment:
    """«Использовать в подписи»: комментарий становится подписью снимка."""

    def _published_photo(self, baseball, **kwargs):
        return PhotoFactory(
            uploaded_by=UserFactory(),
            sport=baseball,
            status=Status.PUBLISHED,
            # У фото нет текста, пока его не заполнили: фабричный заголовок
            # сделал бы подпись непустой и скрыл бы кнопку.
            title="",
            **kwargs,
        )

    def _comment(self, photo, **kwargs):
        data = {"object_id": photo.pk, "status": Status.PUBLISHED}
        data.update(kwargs)
        return CommentFactory(**data)

    def test_link_visible_to_author(self, client, baseball):
        photo = self._published_photo(baseball)
        comment = self._comment(photo)
        client.force_login(photo.uploaded_by)

        page = client.get(photo.get_absolute_url()).content.decode()

        assert "Использовать в подписи" in page
        edit_url = reverse("photos:photo_edit", args=[photo.pk])
        assert f"{edit_url}?from_comment={comment.pk}#caption" in page

    def test_link_visible_to_moderator(self, client, baseball):
        photo = self._published_photo(baseball)
        self._comment(photo)
        client.force_login(ModeratorFactory())

        page = client.get(photo.get_absolute_url()).content.decode()

        assert "Использовать в подписи" in page

    def test_no_link_when_caption_filled(self, client, baseball):
        photo = self._published_photo(baseball, caption="Уже подписано")
        self._comment(photo)
        client.force_login(photo.uploaded_by)

        page = client.get(photo.get_absolute_url()).content.decode()

        assert "Использовать в подписи" not in page

    def test_no_link_for_outsider(self, client, baseball):
        photo = self._published_photo(baseball)
        self._comment(photo)
        client.force_login(UserFactory())

        page = client.get(photo.get_absolute_url()).content.decode()

        assert "Использовать в подписи" not in page

    def test_no_link_for_anonymous(self, client, baseball):
        photo = self._published_photo(baseball)
        self._comment(photo)

        page = client.get(photo.get_absolute_url()).content.decode()

        assert "Использовать в подписи" not in page

    def test_no_link_under_draft_comment(self, client, baseball):
        photo = self._published_photo(baseball)
        # Черновик видит только его автор: он же и владелец фото.
        self._comment(photo, author=photo.uploaded_by, status=Status.DRAFT)
        client.force_login(photo.uploaded_by)

        page = client.get(photo.get_absolute_url()).content.decode()

        assert "Использовать в подписи" not in page

    def test_htmx_response_keeps_link(self, client, baseball):
        photo = self._published_photo(baseball)
        client.force_login(photo.uploaded_by)

        response = client.post(
            reverse("comments:add"),
            {
                "target": "photo",
                "object_id": photo.pk,
                "text": "слева Макаров",
                "next": photo.get_absolute_url(),
            },
            headers={"HX-Request": "true"},
        )

        assert response.status_code == 200
        page = response.content.decode()
        assert "Использовать в подписи" in page

    def test_get_from_comment_fills_empty_caption(self, client, baseball):
        photo = self._published_photo(baseball)
        comment = self._comment(photo, text="слева Макаров")
        client.force_login(photo.uploaded_by)

        page = _edit_page(client, photo, comment.pk)

        assert "слева Макаров" in page
        assert 'id="caption"' in page

    def test_filled_caption_is_not_overwritten(self, client, baseball):
        photo = self._published_photo(baseball, caption="Старая подпись")
        comment = self._comment(photo, text="слева Макаров")
        client.force_login(photo.uploaded_by)

        page = _edit_page(client, photo, comment.pk)

        assert "Старая подпись" in page
        assert "слева Макаров" not in page

    def test_comment_of_another_photo_is_ignored(self, client, baseball):
        photo = self._published_photo(baseball)
        other_photo = self._published_photo(baseball)
        comment = self._comment(other_photo, text="слева Макаров")
        client.force_login(photo.uploaded_by)

        page = _edit_page(client, photo, comment.pk)

        assert "слева Макаров" not in page

    def test_hidden_comment_is_ignored(self, client, baseball):
        photo = self._published_photo(baseball)
        comment = self._comment(photo, text="слева Макаров", status=Status.HIDDEN)
        client.force_login(photo.uploaded_by)

        page = _edit_page(client, photo, comment.pk)

        assert "слева Макаров" not in page

    def test_non_numeric_id_is_ignored(self, client, baseball):
        photo = self._published_photo(baseball)
        client.force_login(photo.uploaded_by)

        response = client.get(
            reverse("photos:photo_edit", args=[photo.pk]) + "?from_comment=abc"
        )

        assert response.status_code == 200


class TestPhotoActionsJourney:
    """Сквозной сценарий 6.4: от отказа до подписи из комментария.

    Отдельные шаги проверяются ниже по файлу; здесь важен стык: каждое
    действие оставляет следующему то, на что тот рассчитывает. Тест ловит
    расхождение между сервисом, представлением и шаблоном, которое
    поштучные проверки пропустили бы.
    """

    def test_author_returns_rejected_photo_and_turns_comment_into_caption(
        self, client, baseball
    ):
        author = UserFactory()
        moderator = ModeratorFactory()
        client.force_login(author)

        # 1. Автор загружает фото: обработка идёт eager-режимом.
        response = client.post(
            reverse("photos:photo_upload"), {"original": make_upload()}
        )
        photo = photo_from_upload(response)
        assert photo.status == Status.DRAFT
        assert photo.processing_status == ProcessingStatus.PROCESSED

        # 2. Модератор отклоняет снимок с причиной.
        assert reject_object(photo, moderator, REASON) is True
        photo.refresh_from_db()

        # 3. Автор видит на странице причину и оба действия.
        page = client.get(photo.get_absolute_url()).content.decode()
        assert REASON in page
        assert "Редактировать" in page
        assert "Отправить на проверку" in page

        # 4. Автор правит данные и возвращает фото в очередь.
        response = client.post(
            reverse("photos:photo_edit", args=[photo.pk]),
            {
                "caption": "",
                "year": 1994,
                "team_name": "",
                "event_name": "",
                "source_origin": "",
                "source_note": "",
            },
        )
        assert response.status_code == 302
        response = client.post(
            reverse("photos:photo_resubmit", args=[photo.pk]),
            {"next": photo.get_absolute_url()},
        )
        assert response.status_code == 302
        photo.refresh_from_db()
        assert photo.status == Status.DRAFT
        assert photo.year == 1994
        assert photo.display_caption == ""
        assert photo.moderation_reason == ""
        assert is_pending(photo) is True

        # 5. Модератор публикует; на странице появляется «Поделиться».
        assert publish_object(photo, moderator) is True
        photo.refresh_from_db()
        page = client.get(photo.get_absolute_url()).content.decode()
        assert "Поделиться" in page
        assert "t.me/share/url" in page

        # 6. Другой человек пишет комментарий с подсказкой.
        commenter = UserFactory()
        other = Client()
        other.force_login(commenter)
        response = other.post(
            reverse("comments:add"),
            {
                "target": "photo",
                "object_id": photo.pk,
                "text": "слева Макаров",
                "next": photo.get_absolute_url(),
            },
        )
        assert response.status_code == 302
        comment = Comment.objects.get(object_id=photo.pk)

        # 7. Автор видит кнопку и получает текст в поле подписи.
        page = client.get(photo.get_absolute_url()).content.decode()
        assert "Использовать в подписи" in page
        edit_url = reverse("photos:photo_edit", args=[photo.pk])
        assert f"{edit_url}?from_comment={comment.pk}#caption" in page

        page = client.get(f"{edit_url}?from_comment={comment.pk}").content.decode()
        assert "слева Макаров" in page
        assert 'id="caption"' in page

        # 8. После сохранения подписи кнопка исчезает: подпись заполнена.
        response = client.post(
            edit_url,
            {
                "caption": "слева Макаров",
                "year": "",
                "team_name": "",
                "event_name": "",
                "source_origin": "",
                "source_note": "",
            },
        )
        assert response.status_code == 302
        photo.refresh_from_db()
        assert photo.caption == "слева Макаров"
        page = client.get(photo.get_absolute_url()).content.decode()
        assert "Использовать в подписи" not in page


def photo_from_upload(response):
    """Фото, созданное первым шагом загрузки, по адресу редиректа.

    Брать `Photo.objects.get()` нельзя: тест не должен зависеть от того,
    сколько снимков осталось от прошлых шагов.
    """
    return Photo.objects.get(pk=response["Location"].split("/")[2])


class TestPhotoPageQueryBudget:
    """Share и подпись из комментария не ходят в базу на странице фото."""

    def test_share_links_do_not_query(self, baseball, django_assert_num_queries):
        request = RequestFactory().get("/")
        photo = PhotoFactory(
            uploaded_by=UserFactory(),
            sport=baseball,
            status=Status.PUBLISHED,
        )

        with django_assert_num_queries(0):
            links = share_links(request, photo)

        assert len(links) == 3

    def test_caption_base_does_not_query_for_author(
        self, baseball, django_assert_num_queries
    ):
        author = UserFactory()
        photo = PhotoFactory(
            uploaded_by=author,
            sport=baseball,
            status=Status.PUBLISHED,
            title="",
        )

        with django_assert_num_queries(0):
            base = caption_edit_base(author, photo)

        assert base == reverse("photos:photo_edit", args=[photo.pk])


class TestTeamsOnPhotoPages:
    """Команды на страницах фото (подэтап 6.9).

    Кнопки блока живут на правке и дополнении, а не на публичной странице:
    инвариант «кнопок модерации на публичных страницах нет» держится.
    """

    def _photo_with_extra(self, author, sport):
        photo = PhotoFactory(
            uploaded_by=author, sport=sport, team=TeamFactory(sport=sport)
        )
        PhotoTeam.objects.create(photo=photo, team=TeamFactory(sport=sport))
        return photo

    def test_author_sees_manage_buttons_on_edit(self, client, baseball):
        author = UserFactory()
        photo = self._photo_with_extra(author, baseball)
        client.force_login(author)

        response = client.get(reverse("photos:photo_edit", args=[photo.pk]))
        html = response.content.decode()

        assert "Сделать основной" in html
        assert "Убрать" in html

    def test_contributor_sees_block_without_manage_buttons(self, client, baseball):
        """Добавлять может любой вошедший, снимать — только по праву."""
        photo = self._photo_with_extra(UserFactory(), baseball)
        client.force_login(UserFactory())

        html = client.get(
            reverse("photos:photo_contribute", args=[photo.pk])
        ).content.decode()

        assert 'id="photo-teams"' in html
        assert "Сделать основной" not in html
        assert "Убрать" not in html

    def test_trusted_sees_manage_buttons_on_contribute(self, client, baseball):
        photo = self._photo_with_extra(UserFactory(), baseball)
        client.force_login(UserFactory(is_trusted=True))

        html = client.get(
            reverse("photos:photo_contribute", args=[photo.pk])
        ).content.decode()

        assert "Сделать основной" in html

    def test_public_photo_has_no_team_management_buttons(self, client, baseball):
        photo = self._photo_with_extra(UserFactory(), baseball)

        html = client.get(photo.get_absolute_url()).content.decode()

        assert "Сделать основной" not in html
        assert "Убрать" not in html

    def test_full_photo_shows_contribute_link_for_teams(self, client, baseball):
        """Пустой список пропусков не должен прятать вход в блок команд."""
        photo = PhotoFactory(
            sport=baseball,
            caption="Финал",
            year=1994,
            team=TeamFactory(sport=baseball),
            event=EventFactory(sport=baseball),
            source_origin="personal",
        )
        PhotoPersonFactory(photo=photo, person=PersonFactory())
        client.force_login(UserFactory())

        html = client.get(photo.get_absolute_url()).content.decode()

        assert "Дополнить сведения" in html
        assert "Чего не хватает" not in html
