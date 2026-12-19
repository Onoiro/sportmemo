"""Тесты письма заявителю о решении по заявке «это я».

Заявитель узнаёт о решении только из письма: своей страницы заявок у
человека нет. Поэтому проверяется письмо в `mail.outbox`: адресат, тема,
текст и ссылки, и отсутствие письма там, где писать некуда или незачем.

Сбой почты не глотается: письмо — единственный канал, которым человек
узнаёт решение, а повтор попытки делает задача.
"""

import pytest
from celery.app.task import Task
from celery.exceptions import Retry
from django.conf import settings
from django.core import mail
from django.urls import reverse
from django.utils import timezone

from apps.catalog.models import NameVisibility
from apps.moderation.emails import notify_claim_decision
from apps.moderation.models import PersonClaimStatus
from apps.moderation.tasks import (
    enqueue_claim_decision_email,
    send_claim_decision_email_task,
)
from tests.factories import PersonClaimFactory, PersonFactory, UserFactory

pytestmark = pytest.mark.django_db

REASON = "Это карточка другого человека"


def _retry_spy(monkeypatch):
    """Записать вызовы `retry`, не давая задаче уйти в повтор."""
    calls = []

    def fake_retry(self, exc=None, countdown=None, **kwargs):
        calls.append(countdown)
        raise Retry()

    monkeypatch.setattr(Task, "retry", fake_retry)
    return calls


class TestClaimDecisionNotification:
    """Подтверждение и отклонение: тема, текст, ссылки и адресат."""

    def test_approved_letter_goes_to_applicant(self, user):
        claim = PersonClaimFactory(user=user, status=PersonClaimStatus.APPROVED)

        assert notify_claim_decision(claim) == 1

        assert mail.outbox[0].to == [user.email]
        assert mail.outbox[0].from_email == settings.DEFAULT_FROM_EMAIL

    def test_approved_subject_and_links(self, user):
        person = PersonFactory(status="published")
        claim = PersonClaimFactory(
            user=user, person=person, status=PersonClaimStatus.APPROVED
        )

        notify_claim_decision(claim)

        subject = mail.outbox[0].subject
        assert "подтверждена" in subject
        assert person.public_name in subject
        body = mail.outbox[0].body
        assert reverse("catalog:person_detail", args=[person.slug]) in body
        assert reverse("catalog:person_update", args=[person.slug]) in body

    def test_rejected_letter_contains_reason(self, user):
        claim = PersonClaimFactory(
            user=user,
            status=PersonClaimStatus.REJECTED,
            reason=REASON,
        )

        assert notify_claim_decision(claim) == 1

        subject = mail.outbox[0].subject
        assert "отклонена" in subject
        body = mail.outbox[0].body
        assert REASON in body
        assert settings.SPORTMEMO_CONTACT_EMAIL in body

    def test_rejected_letter_has_no_edit_link(self, user):
        person = PersonFactory(status="published")
        claim = PersonClaimFactory(
            user=user,
            person=person,
            status=PersonClaimStatus.REJECTED,
            reason=REASON,
        )

        notify_claim_decision(claim)

        body = mail.outbox[0].body
        assert reverse("catalog:person_update", args=[person.slug]) not in body

    def test_hidden_last_name_does_not_leak(self, user):
        person = PersonFactory(
            status="published",
            first_name="Иван",
            last_name="Скрытов",
            name_visibility=NameVisibility.FIRST_NAME_ONLY,
        )
        claim = PersonClaimFactory(
            user=user, person=person, status=PersonClaimStatus.APPROVED
        )

        notify_claim_decision(claim)

        assert "Скрытов" not in mail.outbox[0].subject
        assert "Скрытов" not in mail.outbox[0].body

    def test_claim_without_applicant_sends_nothing(self):
        claim = PersonClaimFactory(user=None, status=PersonClaimStatus.APPROVED)

        assert notify_claim_decision(claim) == 0
        assert mail.outbox == []

    def test_inactive_applicant_gets_nothing(self):
        applicant = UserFactory(is_active=False)
        claim = PersonClaimFactory(user=applicant, status=PersonClaimStatus.APPROVED)

        assert notify_claim_decision(claim) == 0
        assert mail.outbox == []

    def test_anonymized_applicant_gets_nothing(self):
        applicant = UserFactory(anonymized_at=timezone.now())
        claim = PersonClaimFactory(user=applicant, status=PersonClaimStatus.APPROVED)

        assert notify_claim_decision(claim) == 0
        assert mail.outbox == []

    def test_applicant_without_email_gets_nothing(self):
        applicant = UserFactory(email="")
        claim = PersonClaimFactory(user=applicant, status=PersonClaimStatus.APPROVED)

        assert notify_claim_decision(claim) == 0
        assert mail.outbox == []

    def test_smtp_error_is_not_swallowed(self, user, monkeypatch):
        claim = PersonClaimFactory(user=user, status=PersonClaimStatus.APPROVED)

        def broken_send_mail(*args, **kwargs):
            raise OSError("smtp is down")

        monkeypatch.setattr("apps.core.emails.send_mail", broken_send_mail)

        with pytest.raises(OSError):
            notify_claim_decision(claim)


class TestClaimDecisionTask:
    """Задача отправляет письмо, повторяет при сбое и не роняет решение."""

    def test_enqueue_puts_task(self, user, monkeypatch):
        claim = PersonClaimFactory(user=user, status=PersonClaimStatus.APPROVED)
        calls = []
        monkeypatch.setattr(
            send_claim_decision_email_task, "delay", lambda pk: calls.append(pk)
        )

        enqueue_claim_decision_email(claim)

        assert calls == [claim.pk]

    def test_task_sends_letter(self, user):
        claim = PersonClaimFactory(user=user, status=PersonClaimStatus.APPROVED)

        send_claim_decision_email_task.apply(args=[claim.pk], throw=False)

        assert len(mail.outbox) == 1
        assert mail.outbox[0].to == [user.email]

    @pytest.mark.parametrize(("retries", "countdown"), [(0, 60), (1, 120), (2, 240)])
    def test_smtp_failure_is_retried(self, user, monkeypatch, retries, countdown):
        claim = PersonClaimFactory(user=user, status=PersonClaimStatus.APPROVED)
        calls = _retry_spy(monkeypatch)

        def smtp_down(*args, **kwargs):
            raise RuntimeError("smtp is down")

        monkeypatch.setattr("apps.moderation.emails.send_user_email", smtp_down)

        send_claim_decision_email_task.apply(
            args=[claim.pk], retries=retries, throw=False
        )

        assert calls == [countdown]

    def test_last_failure_is_logged_without_raising(self, user, monkeypatch, caplog):
        claim = PersonClaimFactory(user=user, status=PersonClaimStatus.APPROVED)

        def smtp_down(*args, **kwargs):
            raise RuntimeError("smtp is down")

        monkeypatch.setattr("apps.moderation.emails.send_user_email", smtp_down)

        with caplog.at_level("ERROR"):
            result = send_claim_decision_email_task.apply(
                args=[claim.pk],
                retries=send_claim_decision_email_task.max_retries,
                throw=False,
            )

        assert result.successful()
        assert mail.outbox == []
        assert f"#{claim.pk}" in caplog.text

    def test_missing_claim_is_skipped(self, caplog):
        with caplog.at_level("INFO"):
            result = send_claim_decision_email_task.apply(args=[999999], throw=False)

        assert result.successful()
        assert mail.outbox == []
