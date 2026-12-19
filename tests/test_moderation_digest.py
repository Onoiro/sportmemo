"""Тесты ежедневного дайджеста модераторам (подэтап 5.13).

Проверяется поведение, а не вёрстка: что попадает в письмо, кому оно
уходит, что свои объекты и чужая область скрыты, что пустой дайджест
не отправляется и что сбой почты на одном получателе не мешает остальным.

Время создания объекта задаётся через `update()`: `auto_now_add` не даёт
записать его фабрикой, а окно «за сутки» — часть правила.
"""

from datetime import timedelta
from io import StringIO

import pytest
from django.contrib.contenttypes.models import ContentType
from django.core import mail
from django.core.management import call_command
from django.core.management.base import CommandError
from django.utils import timezone

from apps.catalog.models import Team
from apps.core.models import Status
from apps.moderation.digest import (
    DIGEST_ITEM_LIMIT,
    digest_for,
    digest_recipients,
    digest_subject,
)
from apps.moderation.models import ReportStatus
from tests.factories import (
    ModeratorFactory,
    PersonClaimFactory,
    PersonFactory,
    ReportFactory,
    TeamFactory,
    UserFactory,
)

pytestmark = pytest.mark.django_db


def draft_team(sport, author, age=timedelta(0), **kwargs):
    """Черновик команды с заданным возрастом."""
    team = TeamFactory(sport=sport, created_by=author, **kwargs)
    Team.objects.filter(pk=team.pk).update(created_at=timezone.now() - age)
    team.refresh_from_db()
    return team


class TestDigestContent:
    def test_empty_digest_for_moderator_without_work(self, moderator):
        digest = digest_for(moderator)

        assert digest.is_empty
        assert digest.total == 0
        assert all(section.lines == () for section in digest.sections)

    def test_new_and_overdue_are_split_by_age(self, baseball, moderator):
        author = UserFactory()
        fresh = draft_team(baseball, author)
        stale = draft_team(baseball, author, age=timedelta(days=2))

        digest = digest_for(moderator)

        assert digest.new.total == 1
        assert digest.overdue.total == 1
        assert fresh.name in digest.new.lines[0].title
        assert stale.name in digest.overdue.lines[0].title

    def test_own_object_is_not_shown(self, baseball):
        moderator = ModeratorFactory(moderated_sports=[baseball])
        draft_team(baseball, moderator)

        assert digest_for(moderator).is_empty

    def test_other_sport_is_not_shown(self, baseball, softball):
        moderator = ModeratorFactory(moderated_sports=[baseball])
        draft_team(softball, UserFactory())

        assert digest_for(moderator).is_empty

    def test_admin_sees_all_sports(self, baseball, softball, admin_user):
        draft_team(baseball, UserFactory())
        draft_team(softball, UserFactory())

        assert digest_for(admin_user).total == 2

    def test_pending_person_is_included(self, baseball, moderator):
        PersonFactory(status=Status.DRAFT)

        digest = digest_for(moderator)

        assert digest.new.total == 1
        assert digest.new.lines[0].kind == "person"

    def test_section_is_truncated_with_remaining(self, baseball, moderator):
        author = UserFactory()
        for _ in range(DIGEST_ITEM_LIMIT + 3):
            draft_team(baseball, author)

        section = digest_for(moderator).new

        assert section.total == DIGEST_ITEM_LIMIT + 3
        assert len(section.lines) == DIGEST_ITEM_LIMIT
        assert section.remaining == 3

    def test_links_are_absolute(self, baseball, moderator):
        team = draft_team(baseball, UserFactory())

        line = digest_for(moderator).new.lines[0]

        assert line.url == f"https://sportmemo.ru{team.get_absolute_url()}"

    def test_open_reports_are_a_separate_section(self, baseball, moderator):
        team = TeamFactory(sport=baseball, status=Status.PUBLISHED)
        ReportFactory(
            sport=baseball,
            object_id=team.pk,
            content_type=ContentType.objects.get_for_model(Team),
            reason="copyright",
        )

        digest = digest_for(moderator)

        assert digest.reports.total == 1
        line = digest.reports.lines[0]
        assert team.name in line.title
        assert line.author_label == "заявитель"
        assert line.url == f"https://sportmemo.ru{team.get_absolute_url()}"

    def test_resolved_report_is_not_shown(self, baseball, moderator):
        team = TeamFactory(sport=baseball, status=Status.PUBLISHED)
        ReportFactory(
            sport=baseball,
            object_id=team.pk,
            content_type=ContentType.objects.get_for_model(Team),
            status=ReportStatus.RESOLVED,
        )

        assert digest_for(moderator).reports.total == 0

    def test_own_report_is_not_shown(self, baseball, moderator):
        team = TeamFactory(sport=baseball, status=Status.PUBLISHED)
        ReportFactory(
            sport=baseball,
            object_id=team.pk,
            content_type=ContentType.objects.get_for_model(Team),
            reporter=moderator,
            reason="copyright",
        )

        assert digest_for(moderator).reports.total == 0

    def test_people_are_not_attached_to_sport_scope(self, softball):
        """Человек без вида спорта виден модератору любой области."""
        moderator = ModeratorFactory(moderated_sports=[softball])
        PersonFactory(status=Status.DRAFT)

        assert digest_for(moderator).new.total == 1

    def test_open_claim_is_a_separate_section(self, moderator):
        person = PersonFactory(status=Status.PUBLISHED)
        applicant = UserFactory()
        PersonClaimFactory(user=applicant, person=person)

        digest = digest_for(moderator)

        assert digest.claims.total == 1
        line = digest.claims.lines[0]
        assert line.kind == "claim"
        assert line.title == person.public_name
        assert line.author == (applicant.display_name or applicant.email)
        assert line.author_label == "заявитель"
        assert line.url == "https://sportmemo.ru/moderation/claims/"

    def test_own_claim_is_not_shown(self, moderator):
        PersonClaimFactory(
            user=moderator,
            person=PersonFactory(status=Status.PUBLISHED),
        )

        assert digest_for(moderator).claims.total == 0

    def test_claim_without_applicant_is_shown(self, moderator):
        PersonClaimFactory(user=None, person=PersonFactory(status=Status.PUBLISHED))

        digest = digest_for(moderator)

        assert digest.claims.total == 1
        assert digest.claims.lines[0].author == "заявитель неизвестен"

    def test_claim_counts_in_total_and_subject(self, moderator):
        PersonClaimFactory(
            user=UserFactory(),
            person=PersonFactory(status=Status.PUBLISHED),
        )

        digest = digest_for(moderator)

        assert digest.total == 1
        assert "1 объект" in digest_subject(digest)


class TestRecipients:
    def test_recipients_are_moderators_and_admins(self, moderator, admin_user):
        regular = UserFactory()

        recipients = set(digest_recipients().values_list("email", flat=True))

        assert moderator.email in recipients
        assert admin_user.email in recipients
        assert regular.email not in recipients

    def test_anonymized_account_is_skipped(self, moderator):
        moderator.anonymized_at = timezone.now()
        moderator.save(update_fields=["anonymized_at"])

        assert list(digest_recipients()) == []


class TestCommand:
    def test_empty_digest_sends_nothing(self, moderator):
        call_command("moderation_digest")

        assert mail.outbox == []

    def test_digest_letter_is_sent(self, baseball, moderator):
        team = draft_team(baseball, UserFactory())

        call_command("moderation_digest")

        assert len(mail.outbox) == 1
        message = mail.outbox[0]
        assert message.to == [moderator.email]
        assert "SportMemo:" in message.subject
        assert team.name in message.body
        assert "https://sportmemo.ru/moderation/queue/" in message.body

    def test_digest_letter_contains_claims_link(self, moderator):
        PersonClaimFactory(
            user=UserFactory(),
            person=PersonFactory(status=Status.PUBLISHED),
        )

        call_command("moderation_digest")

        assert len(mail.outbox) == 1
        assert "https://sportmemo.ru/moderation/claims/" in mail.outbox[0].body

    def test_dry_run_sends_nothing(self, baseball, moderator):
        draft_team(baseball, UserFactory())
        output = StringIO()

        call_command("moderation_digest", "--dry-run", stdout=output)

        assert mail.outbox == []
        assert moderator.email in output.getvalue()

    def test_user_option_sends_only_to_that_person(self, baseball):
        first = ModeratorFactory(email="first@example.com", moderated_sports=[baseball])
        ModeratorFactory(email="second@example.com", moderated_sports=[baseball])
        draft_team(baseball, UserFactory())

        call_command("moderation_digest", "--user", first.email)

        assert [message.to for message in mail.outbox] == [[first.email]]

    def test_unknown_user_raises(self, moderator):
        with pytest.raises(CommandError):
            call_command("moderation_digest", "--user", "nobody@example.com")

    def test_mail_error_does_not_stop_other_recipients(self, baseball, monkeypatch):
        first = ModeratorFactory(email="first@example.com", moderated_sports=[baseball])
        second = ModeratorFactory(
            email="second@example.com", moderated_sports=[baseball]
        )
        draft_team(baseball, UserFactory())
        called = []

        def flaky(user, digest):
            called.append(user.email)
            if user.email == first.email:
                raise OSError("SMTP недоступен")
            return 1

        monkeypatch.setattr(
            "apps.moderation.management.commands.moderation_digest"
            ".notify_moderator_digest",
            flaky,
        )

        with pytest.raises(CommandError):
            call_command("moderation_digest")

        # Второй получатель получил письмо, несмотря на сбой у первого.
        assert called == [first.email, second.email]
