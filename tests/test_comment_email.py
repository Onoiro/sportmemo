"""Тесты письма автору объекта о новом комментарии.

Проверяется письмо в `mail.outbox`, а не факт вызова: адресат, тема,
текст и абсолютная ссылка. Отсутствие письма проверяется там, где писать
некому или незачем: свой комментарий, неактивный и анонимизированный
автор, черновик, удалённый комментарий и удалённая цель.
"""

import pytest
from celery.app.task import Task
from celery.exceptions import Retry
from django.conf import settings
from django.contrib.contenttypes.models import ContentType
from django.core import mail
from django.urls import reverse
from django.utils import timezone

from apps.comments.emails import notify_target_author
from apps.comments.models import Comment, CommentSettings
from apps.comments.tasks import (
    enqueue_comment_notification,
    send_comment_notification_task,
)
from apps.core.models import Status
from tests.factories import EventFactory, PhotoFactory, TeamFactory, UserFactory

pytestmark = pytest.mark.django_db


def _retry_spy(monkeypatch):
    """Записать вызовы `retry`, не давая задаче уйти в повтор.

    Настоящий `Task.retry` в eager-режиме сразу запускает задачу заново:
    без подмены тест проверял бы пачку вызовов, а не решение «повторить».
    """
    calls = []

    def fake_retry(self, exc=None, countdown=None, **kwargs):
        calls.append(countdown)
        raise Retry()

    monkeypatch.setattr(Task, "retry", fake_retry)
    return calls


def make_comment(target, author, **kwargs):
    """Комментарий к объекту: тип цели и id берутся из самого объекта."""
    data = {
        "author": author,
        "text": "Слева Макаров, справа Петров.",
        "content_type": ContentType.objects.get_for_model(target),
        "object_id": target.pk,
        "status": Status.PUBLISHED,
    }
    data.update(kwargs)
    return Comment.objects.create(**data)


class TestCommentNotification:
    """Адресат, тема, текст и ссылка письма о комментарии."""

    def test_letter_goes_to_photo_author(self, user, other_user, photo):
        other_user.display_name = "Макаров"
        other_user.save(update_fields=["display_name"])
        comment = make_comment(photo, other_user)

        assert notify_target_author(comment) == 1

        assert mail.outbox[0].to == [user.email]
        assert mail.outbox[0].from_email == settings.DEFAULT_FROM_EMAIL
        assert str(photo) in mail.outbox[0].subject
        body = mail.outbox[0].body
        assert comment.text in body
        assert "Макаров" in body

    def test_link_points_to_comments_block(self, user, other_user, photo):
        comment = make_comment(photo, other_user)

        notify_target_author(comment)

        assert photo.get_absolute_url() in mail.outbox[0].body
        assert "#comments-block" in mail.outbox[0].body

    def test_team_author_gets_letter(self, user, other_user):
        team = TeamFactory(created_by=user)
        comment = make_comment(team, other_user)

        assert notify_target_author(comment) == 1
        assert mail.outbox[0].to == [user.email]
        assert str(team) in mail.outbox[0].subject

    def test_event_author_gets_letter(self, user, other_user):
        event = EventFactory(created_by=user)
        comment = make_comment(event, other_user)

        assert notify_target_author(comment) == 1
        assert mail.outbox[0].to == [user.email]
        assert str(event) in mail.outbox[0].subject

    def test_commenter_email_is_not_in_body(self, other_user, photo):
        """Подпись, а не `User.__str__`: иначе адрес утёк бы в письмо."""
        other_user.display_name = ""
        other_user.save(update_fields=["display_name"])
        comment = make_comment(photo, other_user)

        notify_target_author(comment)

        body = mail.outbox[0].body
        assert other_user.email not in body
        assert "Пользователь" in body

    def test_own_comment_gets_nothing(self, user, photo):
        comment = make_comment(photo, user)

        assert notify_target_author(comment) == 0
        assert mail.outbox == []

    def test_draft_comment_gets_nothing(self, user, other_user, photo):
        comment = make_comment(photo, other_user, status=Status.DRAFT)

        assert notify_target_author(comment) == 0
        assert mail.outbox == []

    def test_deleted_comment_gets_nothing(self, user, other_user, photo):
        comment = make_comment(photo, other_user)
        comment.soft_delete()

        assert notify_target_author(comment) == 0
        assert mail.outbox == []

    def test_deleted_target_gets_nothing(self, user, other_user, photo):
        comment = make_comment(photo, other_user)
        photo.soft_delete()

        assert notify_target_author(comment) == 0
        assert mail.outbox == []

    def test_missing_target_gets_nothing(self, user, other_user, photo):
        comment = make_comment(photo, other_user, object_id=999999)

        assert notify_target_author(comment) == 0
        assert mail.outbox == []

    def test_inactive_author_gets_nothing(self, other_user):
        author = UserFactory(is_active=False)
        photo = PhotoFactory(uploaded_by=author)
        comment = make_comment(photo, other_user)

        assert notify_target_author(comment) == 0
        assert mail.outbox == []

    def test_anonymized_author_gets_nothing(self, other_user):
        author = UserFactory(anonymized_at=timezone.now())
        photo = PhotoFactory(uploaded_by=author)
        comment = make_comment(photo, other_user)

        assert notify_target_author(comment) == 0
        assert mail.outbox == []

    def test_author_without_email_gets_nothing(self, user, other_user, photo):
        user.email = ""
        user.save(update_fields=["email"])
        comment = make_comment(photo, other_user)

        assert notify_target_author(comment) == 0
        assert mail.outbox == []

    def test_hidden_comment_gets_nothing(self, user, other_user, photo):
        """Повторный вызов на скрытом комментарии письма не шлёт: задача
        выполняется позже, и статус мог измениться.
        """
        comment = make_comment(photo, other_user, status=Status.HIDDEN)

        assert notify_target_author(comment) == 0
        assert mail.outbox == []


class TestCommentNotificationFromView:
    """Постановка письма из `comments.add`: после коммита, не при черновике."""

    def test_published_comment_queues_letter(
        self, client, user, other_user, photo, django_capture_on_commit_callbacks
    ):
        client.force_login(other_user)

        with django_capture_on_commit_callbacks(execute=True):
            response = client.post(
                reverse("comments:add"),
                {"target": "photo", "object_id": photo.pk, "text": "Слева Макаров"},
            )

        assert response.status_code == 302
        assert Comment.objects.filter(text="Слева Макаров").exists()
        assert mail.outbox[0].to == [user.email]

    def test_letter_is_not_sent_before_commit(self, client, user, other_user, photo):
        """`on_commit` без коммита: письмо о несохранённом не уходит."""
        client.force_login(other_user)

        client.post(
            reverse("comments:add"),
            {"target": "photo", "object_id": photo.pk, "text": "Слева Макаров"},
        )

        assert mail.outbox == []

    def test_premoderated_comment_queues_nothing(
        self, client, user, other_user, photo, django_capture_on_commit_callbacks
    ):
        settings_obj = CommentSettings.load()
        settings_obj.premoderation = True
        settings_obj.save()
        client.force_login(other_user)

        with django_capture_on_commit_callbacks(execute=True):
            client.post(
                reverse("comments:add"),
                {"target": "photo", "object_id": photo.pk, "text": "Слева Макаров"},
            )

        assert Comment.objects.get(text="Слева Макаров").status == Status.DRAFT
        assert mail.outbox == []

    def test_broker_failure_keeps_comment(
        self,
        client,
        user,
        other_user,
        photo,
        monkeypatch,
        django_capture_on_commit_callbacks,
    ):
        """Redis недоступен — комментарий сохранён, ответ прежний."""
        from apps.comments.tasks import send_comment_notification_task

        def broker_down(*args, **kwargs):
            raise RuntimeError("redis is down")

        monkeypatch.setattr(send_comment_notification_task, "delay", broker_down)
        client.force_login(other_user)

        with django_capture_on_commit_callbacks(execute=True):
            response = client.post(
                reverse("comments:add"),
                {"target": "photo", "object_id": photo.pk, "text": "Слева Макаров"},
            )

        assert response.status_code == 302
        assert Comment.objects.filter(text="Слева Макаров").exists()

    def test_htmx_comment_queues_letter(
        self, client, user, other_user, photo, django_capture_on_commit_callbacks
    ):
        client.force_login(other_user)

        with django_capture_on_commit_callbacks(execute=True):
            response = client.post(
                reverse("comments:add"),
                {"target": "photo", "object_id": photo.pk, "text": "Слева Макаров"},
                headers={"HX-Request": "true"},
            )

        assert response.status_code == 200
        assert mail.outbox[0].to == [user.email]


class TestCommentNotificationTask:
    """Сбой SMTP повторяется, а последний не выходит наружу.

    Комментарий к этому моменту сохранён: отменять его из-за почты
    нельзя, поэтому задача логирует окончательный сбой и молчит.
    """

    @pytest.mark.parametrize(("retries", "countdown"), [(0, 60), (1, 120), (2, 240)])
    def test_smtp_failure_is_retried(
        self, user, other_user, photo, monkeypatch, retries, countdown
    ):
        comment = make_comment(photo, other_user)
        calls = _retry_spy(monkeypatch)

        def smtp_down(*args, **kwargs):
            raise RuntimeError("smtp is down")

        monkeypatch.setattr("apps.comments.emails.send_user_email", smtp_down)

        # `throw=False`: подменённый `retry` поднимает `Retry`, и в eager
        # режиме он вышел бы наружу как ошибка теста.
        send_comment_notification_task.apply(
            args=[comment.pk], retries=retries, throw=False
        )

        assert calls == [countdown]

    def test_last_failure_is_logged_without_raising(
        self, user, other_user, photo, monkeypatch, caplog
    ):
        comment = make_comment(photo, other_user)

        def smtp_down(*args, **kwargs):
            raise RuntimeError("smtp is down")

        monkeypatch.setattr("apps.comments.emails.send_user_email", smtp_down)

        with caplog.at_level("ERROR"):
            result = send_comment_notification_task.apply(
                args=[comment.pk],
                retries=send_comment_notification_task.max_retries,
                throw=False,
            )

        assert result.successful()
        assert mail.outbox == []
        assert f"#{comment.pk}" in caplog.text

    def test_missing_comment_is_skipped(self, caplog):
        """Запись могли удалить, пока задача ждала в очереди."""
        with caplog.at_level("INFO"):
            result = send_comment_notification_task.apply(args=[999999], throw=False)

        assert result.successful()
        assert mail.outbox == []
        assert "#999999" in caplog.text

    def test_enqueue_reports_broker_failure(self, user, other_user, photo, monkeypatch):
        """Недоступный Redis — это `False`, а не исключение для запроса."""
        comment = make_comment(photo, other_user)

        def broker_down(*args, **kwargs):
            raise RuntimeError("redis is down")

        monkeypatch.setattr(send_comment_notification_task, "delay", broker_down)

        assert enqueue_comment_notification(comment) is False
