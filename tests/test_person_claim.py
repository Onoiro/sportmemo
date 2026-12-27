"""Тесты заявки «это я»: модель, уникальность, история, админка."""

from urllib.parse import quote

import pytest
from allauth.account.models import EmailAddress
from django.contrib import admin
from django.contrib.auth.models import AnonymousUser
from django.contrib.contenttypes.models import ContentType
from django.core import mail
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, connection, transaction
from django.test import RequestFactory
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from apps.core.models import Status
from apps.moderation import claims, services
from apps.moderation.forms import (
    MAX_CLAIM_MESSAGE_LENGTH,
    ClaimForm,
    QueueRejectForm,
)
from apps.moderation.models import (
    ModerationAction,
    ModerationActionType,
    PersonClaim,
    PersonClaimStatus,
)
from tests.factories import (
    CommentFactory,
    PersonClaimFactory,
    PersonFactory,
    PhotoFactory,
    UserFactory,
)

pytestmark = pytest.mark.django_db

REASON = "Это карточка другого человека"


class TestPersonClaimModel:
    def test_defaults(self):
        claim = PersonClaim.objects.create(
            user=UserFactory(), person=PersonFactory(status=Status.PUBLISHED)
        )

        assert claim.status == PersonClaimStatus.NEW
        assert claim.message == ""
        assert claim.reason == ""
        assert claim.decided_by is None
        assert claim.decided_at is None

    def test_message_is_saved(self):
        claim = PersonClaimFactory(message="Играл в «Соколах» в 1994 году.")

        claim.refresh_from_db()

        assert claim.message == "Играл в «Соколах» в 1994 году."

    def test_second_open_claim_for_same_pair_is_rejected(self):
        claim = PersonClaimFactory()

        with pytest.raises(IntegrityError), transaction.atomic():
            PersonClaimFactory(user=claim.user, person=claim.person)

    def test_new_claim_allowed_after_rejection(self):
        claim = PersonClaimFactory(status=PersonClaimStatus.REJECTED)

        second = PersonClaimFactory(user=claim.user, person=claim.person)

        assert second.status == PersonClaimStatus.NEW
        assert (
            PersonClaim.objects.filter(user=claim.user, person=claim.person).count()
            == 2
        )

    def test_history_written_on_status_change(self):
        claim = PersonClaimFactory()
        created_count = claim.history.count()

        claim.status = PersonClaimStatus.APPROVED
        claim.save()

        assert claim.history.count() == created_count + 1
        assert claim.history.first().status == PersonClaimStatus.APPROVED

    def test_str_names_person_and_status(self):
        person = PersonFactory(first_name="Иван", last_name="Петров")
        claim = PersonClaimFactory(person=person)

        text = str(claim)

        assert "Петров" in text
        assert "новая" in text


class TestClaimForm:
    def test_valid_message_is_stripped(self):
        form = ClaimForm({"message": "  Играл в «Соколах», 1994 год.  "})

        assert form.is_valid()
        assert form.cleaned_data["message"] == "Играл в «Соколах», 1994 год."

    def test_empty_message_is_invalid(self):
        form = ClaimForm({"message": ""})

        assert not form.is_valid()
        assert "message" in form.errors

    def test_whitespace_message_is_invalid(self):
        form = ClaimForm({"message": "   \n\t  "})

        assert not form.is_valid()
        assert "message" in form.errors
        assert "модератору" in form.errors["message"][0]

    def test_too_long_message_is_invalid(self):
        form = ClaimForm({"message": "а" * (MAX_CLAIM_MESSAGE_LENGTH + 1)})

        assert not form.is_valid()
        assert "message" in form.errors

    def test_help_text_mentions_moderator(self):
        form = ClaimForm()

        assert "модератор" in str(form.fields["message"].help_text)


class TestPersonClaimAdmin:
    def test_registered_and_read_only(self):
        model_admin = admin.site._registry[PersonClaim]

        assert not model_admin.has_add_permission(None)
        assert not model_admin.has_change_permission(None)
        assert not model_admin.has_delete_permission(None)

    def test_all_fields_are_readonly(self):
        model_admin = admin.site._registry[PersonClaim]

        for field in ("user", "person", "message", "status", "reason", "decided_by"):
            assert field in model_admin.readonly_fields

    def test_add_page_is_forbidden(self, client, admin_user):
        client.force_login(admin_user)

        response = client.get("/admin/moderation/personclaim/add/")

        assert response.status_code == 403


class TestOwnerUser:
    def test_no_link_returns_none(self):
        person = PersonFactory()

        assert person.owner_user is None

    def test_active_user_is_owner(self):
        person = PersonFactory(status=Status.PUBLISHED)
        user = UserFactory(person=person)

        assert person.owner_user == user

    def test_inactive_user_is_not_owner(self):
        person = PersonFactory(status=Status.PUBLISHED)
        UserFactory(person=person, is_active=False)

        assert person.owner_user is None

    def test_anonymized_user_is_not_owner(self):
        person = PersonFactory(status=Status.PUBLISHED)
        UserFactory(person=person, anonymized_at=timezone.now())

        assert person.owner_user is None


class TestPersonHasOwner:
    def test_free_card(self):
        assert not claims.person_has_owner(PersonFactory())

    def test_claimed_flag(self):
        person = PersonFactory(is_claimed=True)

        assert claims.person_has_owner(person)

    def test_linked_user(self):
        person = PersonFactory()
        UserFactory(person=person)

        assert claims.person_has_owner(person)


class TestCanClaimNewPerson:
    """Кнопка «Это я» в форме нового человека."""

    def test_signed_in_user_without_card_can_claim(self):
        assert claims.can_claim_new_person(UserFactory())

    def test_anonymous_cannot_claim(self):
        assert not claims.can_claim_new_person(AnonymousUser())
        assert not claims.can_claim_new_person(None)

    def test_anonymized_user_cannot_claim(self):
        user = UserFactory(anonymized_at=timezone.now())

        assert not claims.can_claim_new_person(user)

    def test_user_with_card_cannot_claim(self):
        user = UserFactory(person=PersonFactory(status=Status.PUBLISHED))

        assert not claims.can_claim_new_person(user)


class TestIsClaimable:
    def test_free_published_card_for_signed_in_user(self):
        user = UserFactory()
        person = PersonFactory(status=Status.PUBLISHED)

        assert claims.is_claimable(user, person)

    def test_anonymous_cannot_claim(self):
        person = PersonFactory(status=Status.PUBLISHED)

        assert not claims.is_claimable(AnonymousUser(), person)
        assert not claims.is_claimable(None, person)

    def test_anonymized_user_cannot_claim(self):
        user = UserFactory(anonymized_at=timezone.now())
        person = PersonFactory(status=Status.PUBLISHED)

        assert not claims.is_claimable(user, person)

    def test_user_with_card_cannot_claim_another(self):
        user = UserFactory(person=PersonFactory(status=Status.PUBLISHED))
        person = PersonFactory(status=Status.PUBLISHED)

        assert not claims.is_claimable(user, person)

    def test_draft_card_can_be_claimed(self):
        user = UserFactory()
        person = PersonFactory(status=Status.DRAFT)

        assert claims.is_claimable(user, person)

    def test_hidden_card_cannot_be_claimed(self):
        user = UserFactory()
        person = PersonFactory(status=Status.HIDDEN)

        assert not claims.is_claimable(user, person)

    def test_rejected_card_cannot_be_claimed(self):
        user = UserFactory()
        person = PersonFactory(status=Status.REJECTED)

        assert not claims.is_claimable(user, person)

    def test_deleted_card_cannot_be_claimed(self):
        user = UserFactory()
        person = PersonFactory(status=Status.PUBLISHED)
        person.soft_delete()

        assert not claims.is_claimable(user, person)

    def test_occupied_card_cannot_be_claimed(self):
        user = UserFactory()
        person = PersonFactory(status=Status.PUBLISHED, is_claimed=True)

        assert not claims.is_claimable(user, person)

    def test_open_claim_blocks_second(self):
        claim = PersonClaimFactory(person=PersonFactory(status=Status.PUBLISHED))

        assert not claims.is_claimable(claim.user, claim.person)

    def test_rejected_claim_allows_new(self):
        claim = PersonClaimFactory(
            status=PersonClaimStatus.REJECTED,
            person=PersonFactory(status=Status.PUBLISHED),
        )

        assert claims.is_claimable(claim.user, claim.person)


class TestSubmitClaim:
    def test_creates_open_claim(self):
        user = UserFactory()
        person = PersonFactory(status=Status.PUBLISHED)

        claim = claims.submit_claim(user, person)

        assert claim is not None
        assert claim.status == PersonClaimStatus.NEW
        assert claim.user == user
        assert claim.person == person

    def test_message_is_saved_and_stripped(self):
        user = UserFactory()
        person = PersonFactory(status=Status.PUBLISHED)

        claim = claims.submit_claim(user, person, "  Играл в «Соколах».  ")

        claim.refresh_from_db()
        assert claim.message == "Играл в «Соколах»."

    def test_repeat_does_not_overwrite_message(self):
        claim = PersonClaimFactory(
            message="Первое сообщение",
            person=PersonFactory(status=Status.PUBLISHED),
        )
        result = claims.submit_claim(claim.user, claim.person, "Второе сообщение")

        claim.refresh_from_db()
        assert result is None
        assert claim.message == "Первое сообщение"

    def test_repeat_returns_none(self):
        claim = PersonClaimFactory(person=PersonFactory(status=Status.PUBLISHED))

        assert claims.submit_claim(claim.user, claim.person) is None
        assert PersonClaim.objects.count() == 1

    def test_occupied_card_returns_none(self):
        user = UserFactory()
        person = PersonFactory(status=Status.PUBLISHED, is_claimed=True)

        assert claims.submit_claim(user, person) is None

    def test_draft_card_creates_claim(self):
        user = UserFactory()
        person = PersonFactory(status=Status.DRAFT)

        claim = claims.submit_claim(user, person)

        assert claim is not None
        assert claim.status == PersonClaimStatus.NEW
        assert claim.person == person

    def test_hidden_card_returns_none(self):
        user = UserFactory()
        person = PersonFactory(status=Status.HIDDEN)

        assert claims.submit_claim(user, person) is None

    def test_rejected_card_returns_none(self):
        user = UserFactory()
        person = PersonFactory(status=Status.REJECTED)

        assert claims.submit_claim(user, person) is None

    def test_deleted_card_returns_none(self):
        user = UserFactory()
        person = PersonFactory(status=Status.PUBLISHED)
        person.soft_delete()

        assert claims.submit_claim(user, person) is None

    def test_user_with_other_card_returns_none(self):
        user = UserFactory(person=PersonFactory(status=Status.PUBLISHED))
        person = PersonFactory(status=Status.PUBLISHED)

        assert claims.submit_claim(user, person) is None

    def test_anonymized_user_returns_none(self):
        user = UserFactory(anonymized_at=timezone.now())
        person = PersonFactory(status=Status.PUBLISHED)

        assert claims.submit_claim(user, person) is None

    def test_race_returns_existing_open_claim(self, monkeypatch):
        claim = PersonClaimFactory(person=PersonFactory(status=Status.PUBLISHED))
        monkeypatch.setattr(claims, "is_claimable", lambda user, person: True)

        result = claims.submit_claim(claim.user, claim.person, "Новое сообщение")

        claim.refresh_from_db()
        assert result.pk == claim.pk
        assert PersonClaim.objects.count() == 1
        assert claim.message == "Это я, играл в команде в 1990-е."


class TestClaimBlocker:
    def test_free_published_card_has_no_blocker(self):
        claim = PersonClaimFactory(person=PersonFactory(status=Status.PUBLISHED))

        assert claims.claim_blocker(claim) is None

    def test_missing_applicant(self):
        claim = PersonClaimFactory(
            user=None, person=PersonFactory(status=Status.PUBLISHED)
        )

        assert claims.claim_blocker(claim)

    def test_inactive_applicant(self):
        user = UserFactory(is_active=False)
        claim = PersonClaimFactory(user=user)

        assert claims.claim_blocker(claim)

    def test_anonymized_applicant(self):
        user = UserFactory(anonymized_at=timezone.now())
        claim = PersonClaimFactory(user=user)

        assert claims.claim_blocker(claim)

    def test_applicant_already_has_card(self):
        person = PersonFactory(status=Status.PUBLISHED)
        user = UserFactory(person=PersonFactory(status=Status.PUBLISHED))
        claim = PersonClaimFactory(user=user, person=person)

        assert claims.claim_blocker(claim)

    def test_draft_card_has_no_blocker(self):
        claim = PersonClaimFactory(person=PersonFactory(status=Status.DRAFT))

        assert claims.claim_blocker(claim) is None

    def test_deleted_card(self):
        person = PersonFactory(status=Status.PUBLISHED)
        claim = PersonClaimFactory(person=person)
        person.soft_delete()

        assert claims.claim_blocker(claim) == "Карточка удалена."

    def test_hidden_card(self):
        claim = PersonClaimFactory(person=PersonFactory(status=Status.HIDDEN))

        assert claims.claim_blocker(claim) == "Карточка скрыта модератором."

    def test_rejected_card(self):
        claim = PersonClaimFactory(person=PersonFactory(status=Status.REJECTED))

        assert claims.claim_blocker(claim) == "Карточка отклонена."

    def test_card_owned_by_another_account(self):
        person = PersonFactory(status=Status.PUBLISHED)
        UserFactory(person=person)
        claim = PersonClaimFactory(person=person)

        assert claims.claim_blocker(claim)


class TestClaimStateFor:
    def test_anonymous_gets_none(self):
        person = PersonFactory(status=Status.PUBLISHED)

        state = claims.claim_state_for(AnonymousUser(), person)

        assert state.key == claims.STATE_NONE
        assert not state.can_submit
        assert state.action_url == ""

    def test_owner_gets_none(self):
        person = PersonFactory(status=Status.PUBLISHED)
        user = UserFactory(person=person)

        state = claims.claim_state_for(user, person)

        assert state.key == claims.STATE_NONE
        assert not state.can_submit

    def test_user_with_other_card_gets_none(self):
        user = UserFactory(person=PersonFactory(status=Status.PUBLISHED))
        person = PersonFactory(status=Status.PUBLISHED)

        state = claims.claim_state_for(user, person)

        assert state.key == claims.STATE_NONE

    def test_free_card_is_available(self):
        user = UserFactory()
        person = PersonFactory(status=Status.PUBLISHED)

        state = claims.claim_state_for(user, person)

        assert state.key == claims.STATE_AVAILABLE
        assert state.can_submit
        assert state.message == ""
        assert state.action_url.endswith("/claim/")

    def test_open_claim_is_pending(self):
        claim = PersonClaimFactory(person=PersonFactory(status=Status.PUBLISHED))

        state = claims.claim_state_for(claim.user, claim.person)

        assert state.key == claims.STATE_PENDING
        assert not state.can_submit
        assert state.message == "Заявка на рассмотрении"

    def test_pending_wins_over_occupied_card(self):
        person = PersonFactory(status=Status.PUBLISHED, is_claimed=True)
        claim = PersonClaimFactory(person=person)

        state = claims.claim_state_for(claim.user, person)

        assert state.key == claims.STATE_PENDING

    def test_occupied_card_gets_none(self):
        user = UserFactory()
        person = PersonFactory(status=Status.PUBLISHED, is_claimed=True)

        state = claims.claim_state_for(user, person)

        assert state.key == claims.STATE_NONE

    def test_draft_card_is_available(self):
        user = UserFactory()
        person = PersonFactory(status=Status.DRAFT)

        state = claims.claim_state_for(user, person)

        assert state.key == claims.STATE_AVAILABLE
        assert state.can_submit
        assert state.action_url.endswith("/claim/")

    def test_hidden_card_gets_none(self):
        user = UserFactory()
        person = PersonFactory(status=Status.HIDDEN)

        assert claims.claim_state_for(user, person).key == claims.STATE_NONE

    def test_rejected_card_gets_none(self):
        user = UserFactory()
        person = PersonFactory(status=Status.REJECTED)

        assert claims.claim_state_for(user, person).key == claims.STATE_NONE

    def test_deleted_card_gets_none(self):
        user = UserFactory()
        person = PersonFactory(status=Status.PUBLISHED)
        person.soft_delete()

        assert claims.claim_state_for(user, person).key == claims.STATE_NONE

    def test_rejected_shows_reason_and_allows_resubmit(self):
        claim = PersonClaimFactory(
            status=PersonClaimStatus.REJECTED,
            reason="Это не ваша карточка",
            person=PersonFactory(status=Status.PUBLISHED),
        )

        state = claims.claim_state_for(claim.user, claim.person)

        assert state.key == claims.STATE_REJECTED
        assert state.can_submit
        assert state.reason == "Это не ваша карточка"
        assert state.message == "Заявка отклонена"
        assert state.action_url.endswith("/claim/")


class TestClaimLookups:
    def test_open_claim_for_finds_only_new(self):
        claim = PersonClaimFactory(
            status=PersonClaimStatus.REJECTED,
            person=PersonFactory(status=Status.PUBLISHED),
        )

        assert claims.open_claim_for(claim.user, claim.person) is None

        second = PersonClaimFactory(user=claim.user, person=claim.person)
        assert claims.open_claim_for(claim.user, claim.person) == second

    def test_latest_claim_for_returns_newest(self):
        person = PersonFactory(status=Status.PUBLISHED)
        user = UserFactory()
        PersonClaimFactory(user=user, person=person, status=PersonClaimStatus.REJECTED)
        latest = PersonClaimFactory(user=user, person=person)

        assert claims.latest_claim_for(user, person) == latest

    def test_pending_claims_excludes_own(self):
        moderator = UserFactory()
        own = PersonClaimFactory(user=moderator)
        other = PersonClaimFactory()

        result = list(claims.pending_claims(moderator))

        assert other in result
        assert own not in result

    def test_pending_claims_keeps_claims_without_applicant(self):
        moderator = UserFactory()
        orphan = PersonClaimFactory(user=None)

        result = list(claims.pending_claims(moderator))

        assert orphan in result

    def test_is_own_claim(self):
        claim = PersonClaimFactory()
        assert claims.is_own_claim(claim, claim.user)
        assert not claims.is_own_claim(claim, UserFactory())
        assert not claims.is_own_claim(claim, AnonymousUser())

    def test_is_open_claim(self):
        open_claim = PersonClaimFactory()
        closed = PersonClaimFactory(status=PersonClaimStatus.REJECTED)

        assert claims.is_open_claim(open_claim)
        assert not claims.is_open_claim(closed)

    def test_applicant_label_falls_back_to_email(self):
        user = UserFactory(display_name="", email="no-name@example.com")
        claim = PersonClaimFactory(user=user)

        assert claims.claim_applicant_label(claim) == "no-name@example.com"

    def test_applicant_label_without_applicant(self):
        claim = PersonClaimFactory(user=None)

        assert claims.claim_applicant_label(claim) == "заявитель неизвестен"


def _claim_actions(claim):
    """Записи журнала по заявке: их пишет только сервис решений."""
    return ModerationAction.objects.filter(
        content_type=ContentType.objects.get_for_model(PersonClaim),
        object_id=claim.pk,
    )


def _person_actions(person):
    """Записи журнала по карточке человека: их пишет только сервис решений."""
    return ModerationAction.objects.filter(
        content_type=ContentType.objects.get_for_model(type(person)),
        object_id=person.pk,
    )


class TestApproveClaim:
    def test_approve_links_user_and_marks_person(
        self, moderator, django_capture_on_commit_callbacks
    ):
        claim = PersonClaimFactory()
        applicant = claim.user
        person = claim.person

        with django_capture_on_commit_callbacks(execute=True):
            assert services.approve_claim(claim, moderator)

        claim.refresh_from_db()
        applicant.refresh_from_db()
        person.refresh_from_db()
        assert applicant.person_id == person.pk
        assert person.is_claimed
        assert claim.status == PersonClaimStatus.APPROVED
        assert claim.decided_by == moderator
        assert claim.decided_at is not None
        assert claim.reason == ""

    def test_approve_writes_journal_and_sends_email(
        self, moderator, django_capture_on_commit_callbacks
    ):
        claim = PersonClaimFactory()
        applicant = claim.user

        with django_capture_on_commit_callbacks(execute=True):
            assert services.approve_claim(claim, moderator)

        actions = _claim_actions(claim)
        assert actions.count() == 1
        assert actions.first().action == ModerationActionType.CLAIM_APPROVED
        assert actions.first().moderator == moderator
        assert len(mail.outbox) == 1
        assert mail.outbox[0].to == [applicant.email]

    def test_email_waits_for_commit(
        self, moderator, django_capture_on_commit_callbacks
    ):
        claim = PersonClaimFactory()

        with django_capture_on_commit_callbacks():
            assert services.approve_claim(claim, moderator)

        assert mail.outbox == []

    def test_rolled_back_decision_sends_no_email(self, moderator):
        claim = PersonClaimFactory()

        with pytest.raises(RuntimeError):
            with transaction.atomic():
                assert services.approve_claim(claim, moderator)
                raise RuntimeError("откат")

        assert mail.outbox == []
        claim.refresh_from_db()
        assert claim.status == PersonClaimStatus.NEW

    def test_repeated_decision_returns_false(self, moderator):
        claim = PersonClaimFactory(status=PersonClaimStatus.APPROVED)

        assert not services.approve_claim(claim, moderator)

    def test_non_moderator_is_denied(self):
        claim = PersonClaimFactory()

        with pytest.raises(PermissionDenied):
            services.approve_claim(claim, UserFactory())

    def test_applicant_with_other_card_is_blocked(self, moderator):
        claim = PersonClaimFactory()
        claim.user.person = PersonFactory(status=Status.PUBLISHED)
        claim.user.save(update_fields=["person"])

        assert not services.approve_claim(claim, moderator)

        claim.refresh_from_db()
        claim.person.refresh_from_db()
        assert claim.status == PersonClaimStatus.NEW
        assert not claim.person.is_claimed

    def test_anonymized_applicant_is_blocked(self, moderator):
        claim = PersonClaimFactory()
        claim.user.anonymized_at = timezone.now()
        claim.user.is_active = False
        claim.user.save(update_fields=["anonymized_at", "is_active"])

        assert not services.approve_claim(claim, moderator)

        claim.refresh_from_db()
        assert claim.status == PersonClaimStatus.NEW

    def test_missing_applicant_is_blocked(self, moderator):
        claim = PersonClaimFactory(user=None)

        assert not services.approve_claim(claim, moderator)

        claim.refresh_from_db()
        assert claim.status == PersonClaimStatus.NEW

    def test_occupied_card_is_blocked(self, moderator):
        claim = PersonClaimFactory()
        claim.person.is_claimed = True
        claim.person.save(update_fields=["is_claimed"])

        assert not services.approve_claim(claim, moderator)

        claim.refresh_from_db()
        assert claim.status == PersonClaimStatus.NEW

    def test_draft_person_is_published_and_linked(
        self, moderator, django_capture_on_commit_callbacks
    ):
        claim = PersonClaimFactory()
        applicant = claim.user
        person = claim.person
        person.status = Status.DRAFT
        person.save(update_fields=["status"])

        with django_capture_on_commit_callbacks(execute=True):
            assert services.approve_claim(claim, moderator)

        claim.refresh_from_db()
        applicant.refresh_from_db()
        person.refresh_from_db()
        assert person.status == Status.PUBLISHED
        assert person.moderated_by == moderator
        assert person.moderated_at is not None
        assert applicant.person_id == person.pk
        assert person.is_claimed
        assert claim.status == PersonClaimStatus.APPROVED
        assert len(mail.outbox) == 1
        actions = _claim_actions(claim)
        assert actions.count() == 1
        assert actions.first().action == ModerationActionType.CLAIM_APPROVED
        person_actions = ModerationAction.objects.filter(
            content_type=ContentType.objects.get_for_model(type(person)),
            object_id=person.pk,
        )
        assert person_actions.count() == 1
        assert person_actions.first().action == ModerationActionType.PUBLISH
        assert person_actions.first().moderator == moderator

    def test_published_person_is_not_published_again(
        self, moderator, django_capture_on_commit_callbacks
    ):
        claim = PersonClaimFactory()
        person = claim.person

        with django_capture_on_commit_callbacks(execute=True):
            assert services.approve_claim(claim, moderator)

        assert person.status == Status.PUBLISHED
        assert not _person_actions(person).exists()
        assert _claim_actions(claim).count() == 1
        assert _claim_actions(claim).first().action == (
            ModerationActionType.CLAIM_APPROVED
        )

    @pytest.mark.parametrize(
        "status",
        [Status.HIDDEN, Status.REJECTED],
    )
    def test_hidden_or_rejected_person_is_blocked(
        self, moderator, status, django_capture_on_commit_callbacks
    ):
        person = PersonFactory(status=status)
        claim = PersonClaimFactory(person=person)
        applicant = claim.user

        with django_capture_on_commit_callbacks(execute=True):
            assert not services.approve_claim(claim, moderator)

        claim.refresh_from_db()
        applicant.refresh_from_db()
        person.refresh_from_db()
        assert claim.status == PersonClaimStatus.NEW
        assert applicant.person_id is None
        assert not person.is_claimed
        assert person.status == status
        assert not _claim_actions(claim).exists()
        assert not _person_actions(person).exists()
        assert mail.outbox == []

    def test_deleted_person_is_blocked(
        self, moderator, django_capture_on_commit_callbacks
    ):
        person = PersonFactory(status=Status.PUBLISHED)
        person.deleted_at = timezone.now()
        person.save(update_fields=["deleted_at"])
        claim = PersonClaimFactory(person=person)
        applicant = claim.user

        with django_capture_on_commit_callbacks(execute=True):
            assert not services.approve_claim(claim, moderator)

        claim.refresh_from_db()
        applicant.refresh_from_db()
        person.refresh_from_db()
        assert claim.status == PersonClaimStatus.NEW
        assert applicant.person_id is None
        assert not person.is_claimed
        assert not _claim_actions(claim).exists()
        assert not _person_actions(person).exists()
        assert mail.outbox == []

    def test_publish_failure_returns_false(
        self, moderator, monkeypatch, django_capture_on_commit_callbacks
    ):
        person = PersonFactory(status=Status.DRAFT)
        claim = PersonClaimFactory(person=person)
        applicant = claim.user
        monkeypatch.setattr(services, "publish_object", lambda *a, **k: False)

        with django_capture_on_commit_callbacks(execute=True):
            assert not services.approve_claim(claim, moderator)

        claim.refresh_from_db()
        applicant.refresh_from_db()
        person.refresh_from_db()
        assert claim.status == PersonClaimStatus.NEW
        assert applicant.person_id is None
        assert not person.is_claimed
        assert person.status == Status.DRAFT
        assert not _claim_actions(claim).exists()
        assert not _person_actions(person).exists()
        assert mail.outbox == []

    def test_blocked_claim_writes_no_journal_and_sends_no_email(
        self, moderator, django_capture_on_commit_callbacks
    ):
        claim = PersonClaimFactory(user=None)

        with django_capture_on_commit_callbacks(execute=True):
            assert not services.approve_claim(claim, moderator)

        assert _claim_actions(claim).count() == 0
        assert mail.outbox == []


class TestRejectClaim:
    def test_reject_writes_status_journal_and_email(
        self, moderator, django_capture_on_commit_callbacks
    ):
        claim = PersonClaimFactory()
        applicant = claim.user

        with django_capture_on_commit_callbacks(execute=True):
            assert services.reject_claim(claim, moderator, REASON)

        claim.refresh_from_db()
        assert claim.status == PersonClaimStatus.REJECTED
        assert claim.decided_by == moderator
        assert claim.decided_at is not None
        assert claim.reason == REASON
        actions = _claim_actions(claim)
        assert actions.count() == 1
        assert actions.first().action == ModerationActionType.CLAIM_REJECTED
        assert actions.first().reason == REASON
        assert len(mail.outbox) == 1
        assert mail.outbox[0].to == [applicant.email]
        assert REASON in mail.outbox[0].body

    def test_empty_reason_raises(self, moderator):
        claim = PersonClaimFactory()

        with pytest.raises(ValueError):
            services.reject_claim(claim, moderator, "   ")

        claim.refresh_from_db()
        assert claim.status == PersonClaimStatus.NEW

    def test_repeated_decision_returns_false(self, moderator):
        claim = PersonClaimFactory(status=PersonClaimStatus.REJECTED, reason="x")

        assert not services.reject_claim(claim, moderator, REASON)

    def test_non_moderator_is_denied(self):
        claim = PersonClaimFactory()

        with pytest.raises(PermissionDenied):
            services.reject_claim(claim, UserFactory(), REASON)

    def test_rejected_claim_can_be_submitted_again(self, moderator):
        claim = PersonClaimFactory()

        assert services.reject_claim(claim, moderator, REASON)

        second = claims.submit_claim(claim.user, claim.person)
        assert second is not None
        assert second.pk != claim.pk


class TestOwnerLabel:
    def test_empty_when_card_is_not_claimed(self, user):
        person = PersonFactory(status=Status.PUBLISHED)

        assert claims.owner_label(user, person) == ""

    def test_empty_when_claimed_without_user(self, user):
        person = PersonFactory(status=Status.PUBLISHED, is_claimed=True)

        assert claims.owner_label(user, person) == ""

    def test_owner_sees_confirmed_label(self, user):
        person = PersonFactory(status=Status.PUBLISHED, is_claimed=True)
        user.person = person
        user.save(update_fields=["person"])

        assert claims.owner_label(user, person) == ("Это я — подтверждено модератором")

    def test_other_user_sees_public_label(self, user):
        person = PersonFactory(status=Status.PUBLISHED, is_claimed=True)
        user.person = person
        user.save(update_fields=["person"])

        assert claims.owner_label(UserFactory(), person) == (
            "Карточку ведёт сам человек"
        )

    def test_anonymous_sees_public_label(self, user):
        person = PersonFactory(status=Status.PUBLISHED, is_claimed=True)
        user.person = person
        user.save(update_fields=["person"])

        assert claims.owner_label(AnonymousUser(), person) == (
            "Карточку ведёт сам человек"
        )


CLAIMS_URL = reverse("moderation:claims")


def decide_url(pk):
    return reverse("moderation:claim_decide", args=[pk])


def page_cards(user, page=""):
    """Карточки очереди заявок без обращения к представлению."""
    request = RequestFactory().get(f"/moderation/claims/{page}")
    return claims.claims_page(user, request)[1]


def card_pks(user):
    return [card.pk for card in page_cards(user)]


class TestClaimsQueue:
    """В очередь попадают только открытые заявки без своих."""

    def test_new_claim_is_listed(self, moderator):
        claim = PersonClaimFactory()

        assert claim.pk in card_pks(moderator)

    def test_approved_claim_is_hidden(self, moderator):
        claim = PersonClaimFactory(status=PersonClaimStatus.APPROVED)

        assert claim.pk not in card_pks(moderator)

    def test_rejected_claim_is_hidden(self, moderator):
        claim = PersonClaimFactory(status=PersonClaimStatus.REJECTED, reason="не то")

        assert claim.pk not in card_pks(moderator)

    def test_oldest_claim_goes_first(self, moderator):
        older = PersonClaimFactory()
        newer = PersonClaimFactory()

        pks = card_pks(moderator)

        assert pks.index(older.pk) < pks.index(newer.pk)

    def test_own_claim_is_not_listed(self, moderator):
        own = PersonClaimFactory(user=moderator)

        assert own.pk not in card_pks(moderator)

    def test_claim_without_applicant_is_listed(self, moderator):
        orphan = PersonClaimFactory(user=None)

        assert orphan.pk in card_pks(moderator)

    def test_moderator_without_sport_scope_sees_the_queue(self, moderator):
        """Области у человека нет: очередь общая для всех модераторов."""
        moderator.moderated_sports.clear()
        claim = PersonClaimFactory()

        assert claim.pk in card_pks(moderator)

    def test_card_prints_public_name_not_display_name(self, moderator):
        person = PersonFactory(
            first_name="Алексей",
            last_name="Петров",
            name_visibility="first_name_only",
            status=Status.PUBLISHED,
        )
        PersonClaimFactory(person=person)

        card = page_cards(moderator)[0]

        assert card.name == "Алексей П."
        assert "Петров" not in card.name
        assert card.last_name == "Петров"

    def test_card_has_links_and_edit_url(self, moderator):
        claim = PersonClaimFactory()

        card = page_cards(moderator)[0]

        assert card.person_url == claim.person.get_absolute_url()
        assert card.edit_url == reverse(
            "catalog:person_update", args=[claim.person.slug]
        )

    def test_card_has_no_public_link_for_draft(self, moderator):
        PersonClaimFactory(person=PersonFactory(status=Status.DRAFT))

        card = page_cards(moderator)[0]

        assert card.person_url is None
        assert card.edit_url

    def test_card_has_no_public_link_for_deleted_person(self, moderator):
        person = PersonFactory(status=Status.PUBLISHED)
        PersonClaimFactory(person=person)
        person.soft_delete()

        card = page_cards(moderator)[0]

        assert card.person_url is None

    def test_card_shows_blocker_for_occupied_card(self, moderator):
        claim = PersonClaimFactory(
            person=PersonFactory(status=Status.PUBLISHED, is_claimed=True)
        )

        card = page_cards(moderator)[0]

        assert card.blocker
        assert claim.pk == card.pk

    def test_card_has_no_blocker_for_free_card(self, moderator):
        PersonClaimFactory()

        card = page_cards(moderator)[0]

        assert card.blocker == ""

    def test_card_has_draft_note_for_draft(self, moderator):
        PersonClaimFactory(person=PersonFactory(status=Status.DRAFT))

        card = page_cards(moderator)[0]

        assert card.draft_note == "Черновик: подтверждение опубликует карточку."
        assert card.blocker == ""

    def test_card_has_no_draft_note_for_published(self, moderator):
        PersonClaimFactory()

        card = page_cards(moderator)[0]

        assert card.draft_note == ""


class TestClaimPageNote:
    def test_draft_card_has_notice(self):
        person = PersonFactory(status=Status.DRAFT)

        note = claims.claim_page_note(person)

        assert "не опубликована" in note

    def test_published_card_has_no_notice(self):
        person = PersonFactory(status=Status.PUBLISHED)

        assert claims.claim_page_note(person) == ""


class TestClaimCardApplicant:
    """Карточка заявки показывает заявителя так, чтобы было что решать."""

    def test_card_has_applicant_details(self, moderator):
        user = UserFactory(email="claimant@example.com")
        PhotoFactory(uploaded_by=user)
        photo = PhotoFactory(uploaded_by=user)
        CommentFactory(author=user, object_id=photo.pk)
        CommentFactory(author=user, object_id=photo.pk)
        claim = PersonClaimFactory(user=user, message="Играл в «Соколах».")

        card = page_cards(moderator)[0]

        assert card.applicant == (user.display_name or user.email)
        assert card.applicant_url == reverse("moderation:user_detail", args=[user.pk])
        assert card.applicant_email == "claimant@example.com"
        assert card.applicant_email_url == "mailto:claimant@example.com"
        assert card.applicant_joined == user.date_joined
        assert card.applicant_email_status == "email не подтверждён"
        assert card.applicant_activity == "Фото: 2 · Комментариев: 2"
        assert card.message_text == "Играл в «Соколах»."
        assert card.pk == claim.pk

    def test_verified_email_is_reported(self, moderator):
        user = UserFactory(email="verified@example.com")
        EmailAddress.objects.create(
            user=user, email=user.email, primary=True, verified=True
        )
        PersonClaimFactory(user=user)

        card = page_cards(moderator)[0]

        assert card.applicant_email_status == "email подтверждён"

    def test_empty_message_has_placeholder(self, moderator):
        PersonClaimFactory(message="")

        card = page_cards(moderator)[0]

        assert card.message_text == "Заявитель не оставил пояснения."

    def test_missing_applicant_gives_empty_fields(self, moderator):
        PersonClaimFactory(user=None)

        card = page_cards(moderator)[0]

        assert card.applicant == "заявитель неизвестен"
        assert card.applicant_url == ""
        assert card.applicant_email == ""
        assert card.applicant_email_url == ""
        assert card.applicant_joined is None
        assert card.applicant_email_status == ""
        assert card.applicant_activity == ""

    def test_anonymized_applicant_has_no_mailto(self, moderator):
        user = UserFactory(anonymized_at=timezone.now())
        PersonClaimFactory(user=user)

        card = page_cards(moderator)[0]

        assert card.applicant_url == ""
        assert card.applicant_email == ""
        assert card.applicant_email_url == ""
        assert card.applicant_email_status == "Аккаунт удалён"

    def test_query_count_does_not_grow_with_cards(self, moderator):
        PersonClaimFactory()

        def count_queries():
            with CaptureQueriesContext(connection) as ctx:
                page_cards(moderator)
            return len(ctx)

        with_one = count_queries()
        PersonClaimFactory()
        PersonClaimFactory()

        assert count_queries() == with_one

    def test_template_prints_applicant_and_message(self, client, moderator):
        user = UserFactory(email="claimant@example.com")
        PersonClaimFactory(
            user=user,
            message="Первая строка\nвторая строка",
        )
        client.force_login(moderator)

        html = client.get(CLAIMS_URL).content.decode()

        assert reverse("moderation:user_detail", args=[user.pk]) in html
        assert "mailto:claimant@example.com" in html
        assert "Первая строка" in html
        assert "Аккаунт заявителя" in html
        assert "Проверьте сообщение заявителя" in html

    def test_template_prints_placeholder_for_empty_message(self, client, moderator):
        PersonClaimFactory(message="")
        client.force_login(moderator)

        html = client.get(CLAIMS_URL).content.decode()

        assert "Заявитель не оставил пояснения." in html


class TestClaimsPageAccess:
    """Страница очереди заявок: вход, роль и метатеги."""

    def test_anonymous_is_redirected_to_login(self, client):
        response = client.get(CLAIMS_URL)

        assert response.status_code == 302
        assert reverse("account_login") in response["Location"]

    def test_plain_user_gets_403(self, client, user):
        client.force_login(user)

        assert client.get(CLAIMS_URL).status_code == 403

    def test_moderator_opens_page(self, client, moderator):
        claim = PersonClaimFactory()
        client.force_login(moderator)

        response = client.get(CLAIMS_URL)

        assert response.status_code == 200
        assert claim.pk in [card.pk for card in response.context["cards"]]

    def test_page_is_closed_from_indexing(self, client, moderator):
        client.force_login(moderator)

        html = client.get(CLAIMS_URL).content.decode()

        assert "noindex" in html
        assert "nofollow" in html

    def test_empty_queue_shows_placeholder(self, client, moderator):
        client.force_login(moderator)

        html = client.get(CLAIMS_URL).content.decode()

        assert "Заявок нет" in html


class TestClaimsTemplate:
    """Шаблон печатает готовые поля и не решает за модератора."""

    def test_card_has_approve_form_and_reject_details(self, client, moderator):
        PersonClaimFactory()
        client.force_login(moderator)

        html = client.get(CLAIMS_URL).content.decode()

        assert 'value="approve"' in html
        assert "<details" in html
        assert "Причину увидит заявитель." in html

    def test_blocked_card_hides_approve_button(self, client, moderator):
        PersonClaimFactory(
            person=PersonFactory(status=Status.PUBLISHED, is_claimed=True)
        )
        client.force_login(moderator)

        html = client.get(CLAIMS_URL).content.decode()

        assert 'value="approve"' not in html
        assert "Карточка уже принадлежит другому аккаунту." in html
        assert "<details" in html

    def test_draft_card_shows_draft_note_and_approve_button(self, client, moderator):
        PersonClaimFactory(person=PersonFactory(status=Status.DRAFT))
        client.force_login(moderator)

        html = client.get(CLAIMS_URL).content.decode()

        assert "Черновик: подтверждение опубликует карточку." in html
        assert 'value="approve"' in html
        assert "Карточка удалена." not in html

    def test_navbar_has_claims_link(self, client, moderator):
        client.force_login(moderator)

        html = client.get(CLAIMS_URL).content.decode()

        assert CLAIMS_URL in html
        assert "Заявки «это я»" in html


class TestClaimDecideApprove:
    """Подтверждение: связь, флаг, журнал и письмо заявителю."""

    def test_approve_links_account_and_logs(
        self, client, moderator, django_capture_on_commit_callbacks
    ):
        claim = PersonClaimFactory()
        applicant = claim.user
        person = claim.person
        client.force_login(moderator)

        with django_capture_on_commit_callbacks(execute=True):
            response = client.post(
                decide_url(claim.pk), {"action": "approve"}, follow=True
            )

        claim.refresh_from_db()
        applicant.refresh_from_db()
        person.refresh_from_db()
        assert response.status_code == 200
        assert applicant.person_id == person.pk
        assert person.is_claimed
        assert claim.status == PersonClaimStatus.APPROVED
        assert claim.decided_by_id == moderator.pk
        actions = _claim_actions(claim)
        assert actions.count() == 1
        assert actions.first().action == ModerationActionType.CLAIM_APPROVED
        assert len(mail.outbox) == 1
        assert mail.outbox[0].to == [applicant.email]
        assert "Заявка подтверждена: карточка связана с аккаунтом." in (
            response.content.decode()
        )

    def test_approve_draft_publishes_and_shows_message(
        self, client, moderator, django_capture_on_commit_callbacks
    ):
        person = PersonFactory(status=Status.DRAFT)
        claim = PersonClaimFactory(person=person)
        applicant = claim.user
        client.force_login(moderator)

        with django_capture_on_commit_callbacks(execute=True):
            response = client.post(
                decide_url(claim.pk), {"action": "approve"}, follow=True
            )

        claim.refresh_from_db()
        applicant.refresh_from_db()
        person.refresh_from_db()
        assert response.status_code == 200
        assert person.status == Status.PUBLISHED
        assert applicant.person_id == person.pk
        assert person.is_claimed
        assert claim.status == PersonClaimStatus.APPROVED
        html = response.content.decode()
        assert "Заявка подтверждена: карточка опубликована и связана" in html
        assert "с аккаунтом." in html

    def test_approve_returns_to_next(self, client, moderator):
        claim = PersonClaimFactory()
        client.force_login(moderator)
        target = CLAIMS_URL + "?page=2"

        response = client.post(
            decide_url(claim.pk), {"action": "approve", "next": target}
        )

        assert response.status_code == 302
        assert response["Location"] == target

    def test_blocked_claim_changes_nothing(self, client, moderator):
        claim = PersonClaimFactory()
        claim.user.person = PersonFactory(status=Status.PUBLISHED)
        claim.user.save(update_fields=["person"])
        client.force_login(moderator)

        response = client.post(decide_url(claim.pk), {"action": "approve"}, follow=True)

        claim.refresh_from_db()
        assert claim.status == PersonClaimStatus.NEW
        assert "У заявителя уже есть карточка." in response.content.decode()
        assert not _claim_actions(claim).exists()

    def test_service_false_shows_already_handled(self, client, moderator, monkeypatch):
        """Сверхузкая гонка: проверка прошла, решение принял другой."""
        claim = PersonClaimFactory()
        client.force_login(moderator)
        monkeypatch.setattr(
            "apps.moderation.views.services.approve_claim",
            lambda *args, **kwargs: False,
        )

        response = client.post(decide_url(claim.pk), {"action": "approve"}, follow=True)

        html = response.content.decode()
        claim.refresh_from_db()
        assert "Уже обработано" in html
        assert "Заявка подтверждена" not in html
        assert claim.status == PersonClaimStatus.NEW


class TestClaimDecideReject:
    """Отклонение: причина обязательна и доходит до заявителя."""

    def test_reject_keeps_reason_and_logs(
        self, client, moderator, django_capture_on_commit_callbacks
    ):
        claim = PersonClaimFactory()
        client.force_login(moderator)

        with django_capture_on_commit_callbacks(execute=True):
            response = client.post(
                decide_url(claim.pk),
                {"action": "reject", "reason": "  это не вы  "},
                follow=True,
            )

        claim.refresh_from_db()
        assert response.status_code == 200
        assert claim.status == PersonClaimStatus.REJECTED
        assert claim.decided_by_id == moderator.pk
        assert claim.reason == "это не вы"
        actions = _claim_actions(claim)
        assert actions.count() == 1
        assert actions.first().action == ModerationActionType.CLAIM_REJECTED
        assert actions.first().reason == "это не вы"
        assert len(mail.outbox) == 1
        assert "это не вы" in mail.outbox[0].body
        assert "Заявка отклонена, заявитель увидит причину." in (
            response.content.decode()
        )

    @pytest.mark.parametrize("reason", ["", "   "])
    def test_empty_reason_changes_nothing(self, client, moderator, reason):
        claim = PersonClaimFactory()
        client.force_login(moderator)

        response = client.post(
            decide_url(claim.pk), {"action": "reject", "reason": reason}
        )

        claim.refresh_from_db()
        assert response.status_code == 302
        assert claim.status == PersonClaimStatus.NEW
        assert not _claim_actions(claim).exists()

    def test_empty_reason_shows_form_error(self, client, moderator):
        claim = PersonClaimFactory()
        client.force_login(moderator)

        response = client.post(
            decide_url(claim.pk),
            {"action": "reject", "reason": "   "},
            follow=True,
        )

        expected = str(QueueRejectForm({"reason": "   "}).errors["reason"][0])
        assert expected in response.content.decode()


class TestClaimDecideOwnAndAccess:
    """Свою заявку решает другой модератор; чужие права не открывают."""

    @pytest.mark.parametrize("action", ["approve", "reject"])
    def test_own_claim_cannot_be_decided(self, client, moderator, action):
        claim = PersonClaimFactory(user=moderator)
        client.force_login(moderator)

        response = client.post(
            decide_url(claim.pk), {"action": action, "reason": "своё"}
        )

        claim.refresh_from_db()
        assert response.status_code == 404
        assert claim.status == PersonClaimStatus.NEW
        assert not _claim_actions(claim).exists()

    def test_own_decided_claim_gives_404_not_already_handled(self, client, moderator):
        """«Своя» проверяется до статуса, иначе подсказка о существовании."""
        claim = PersonClaimFactory(
            user=moderator, status=PersonClaimStatus.REJECTED, reason="x"
        )
        client.force_login(moderator)

        response = client.post(decide_url(claim.pk), {"action": "approve"}, follow=True)

        assert response.status_code == 404
        assert "Уже обработано" not in response.content.decode()

    def test_missing_claim_gives_404(self, client, moderator):
        client.force_login(moderator)

        response = client.post(decide_url(999999), {"action": "approve"})

        assert response.status_code == 404

    def test_plain_user_gets_403(self, client, user):
        claim = PersonClaimFactory()
        client.force_login(user)

        response = client.post(decide_url(claim.pk), {"action": "approve"})

        claim.refresh_from_db()
        assert response.status_code == 403
        assert claim.status == PersonClaimStatus.NEW
        assert not _claim_actions(claim).exists()

    def test_get_is_not_allowed(self, client, moderator):
        claim = PersonClaimFactory()
        client.force_login(moderator)

        assert client.get(decide_url(claim.pk)).status_code == 405

    def test_unknown_action_is_bad_request(self, client, moderator):
        claim = PersonClaimFactory()
        client.force_login(moderator)

        response = client.post(decide_url(claim.pk), {"action": "delete"})

        claim.refresh_from_db()
        assert response.status_code == 400
        assert claim.status == PersonClaimStatus.NEW

    def test_anonymous_is_redirected_to_login(self, client):
        claim = PersonClaimFactory()

        response = client.post(decide_url(claim.pk), {"action": "approve"})

        assert response.status_code == 302
        assert reverse("account_login") in response["Location"]

    def test_anonymous_returns_to_claims_not_to_post_address(self, client):
        """`next` обязан открываться GET-ом: иначе петля входа."""
        claim = PersonClaimFactory()

        response = client.post(
            decide_url(claim.pk), {"action": "approve", "next": CLAIMS_URL}
        )

        assert response.status_code == 302
        location = response["Location"]
        assert reverse("account_login") in location
        assert "next=" + quote(CLAIMS_URL) in location
        assert decide_url(claim.pk) not in location

    def test_anonymous_post_without_next_returns_to_claims(self, client):
        claim = PersonClaimFactory()

        response = client.post(decide_url(claim.pk), {"action": "approve"})

        assert "next=" + quote(CLAIMS_URL) in response["Location"]

    def test_anonymous_post_ignores_foreign_next(self, client):
        claim = PersonClaimFactory()

        response = client.post(
            decide_url(claim.pk),
            {"action": "approve", "next": "https://evil.example/"},
        )

        location = response["Location"]
        assert "evil.example" not in location
        assert "next=" + quote(CLAIMS_URL) in location


class TestClaimDecideRace:
    """Заявка уже решена другим модератором."""

    def test_reject_after_approval_is_refused(self, client, moderator):
        claim = PersonClaimFactory(status=PersonClaimStatus.APPROVED)
        client.force_login(moderator)

        response = client.post(
            decide_url(claim.pk),
            {"action": "reject", "reason": "передумал"},
            follow=True,
        )

        claim.refresh_from_db()
        assert claim.status == PersonClaimStatus.APPROVED
        assert claim.reason == ""
        assert not _claim_actions(claim).exists()
        assert "Уже обработано" in response.content.decode()

    def test_second_approval_is_refused(self, client, moderator):
        claim = PersonClaimFactory(status=PersonClaimStatus.APPROVED)
        client.force_login(moderator)

        response = client.post(decide_url(claim.pk), {"action": "approve"}, follow=True)

        assert not _claim_actions(claim).exists()
        assert "Уже обработано" in response.content.decode()


class TestClaimMerge:
    """Слияние дубликатов переносит заявки и связь «это я»."""

    def test_claims_are_moved_to_target(self):
        source = PersonFactory()
        target = PersonFactory()
        claim = PersonClaimFactory(person=source)

        source.merge_into(target)

        claim.refresh_from_db()
        assert claim.person == target

    def test_duplicate_open_claim_is_dropped(self):
        source = PersonFactory()
        target = PersonFactory()
        user = UserFactory()
        PersonClaimFactory(user=user, person=target)
        PersonClaimFactory(user=user, person=source)

        source.merge_into(target)

        open_claims = target.claims.filter(user=user, status=PersonClaimStatus.NEW)
        assert open_claims.count() == 1
        assert not source.claims.exists()

    def test_closed_claim_is_kept_even_with_same_open_claim(self):
        source = PersonFactory()
        target = PersonFactory()
        user = UserFactory()
        PersonClaimFactory(user=user, person=target)
        old = PersonClaimFactory(
            user=user, person=source, status=PersonClaimStatus.REJECTED
        )

        source.merge_into(target)

        old.refresh_from_db()
        assert old.person == target
        assert target.claims.filter(user=user).count() == 2

    def test_owner_link_moves_to_free_target(self):
        source = PersonFactory(is_claimed=True)
        target = PersonFactory()
        owner = UserFactory(person=source)

        source.merge_into(target)

        owner.refresh_from_db()
        target.refresh_from_db()
        assert owner.person == target
        assert target.is_claimed

    def test_owner_link_stays_when_target_is_taken(self):
        source = PersonFactory(is_claimed=True)
        target = PersonFactory(is_claimed=True)
        owner = UserFactory(person=source)
        UserFactory(person=target)

        source.merge_into(target)

        owner.refresh_from_db()
        target.refresh_from_db()
        assert owner.person == source
        assert target.is_claimed
