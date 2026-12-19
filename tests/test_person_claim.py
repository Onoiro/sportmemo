"""Тесты заявки «это я»: модель, уникальность, история, админка."""

import pytest
from django.contrib import admin
from django.contrib.auth.models import AnonymousUser
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.core.models import Status
from apps.moderation import claims
from apps.moderation.models import PersonClaim, PersonClaimStatus
from tests.factories import PersonClaimFactory, PersonFactory, UserFactory

pytestmark = pytest.mark.django_db


class TestPersonClaimModel:
    def test_defaults(self):
        claim = PersonClaim.objects.create(
            user=UserFactory(), person=PersonFactory(status=Status.PUBLISHED)
        )

        assert claim.status == PersonClaimStatus.NEW
        assert claim.reason == ""
        assert claim.decided_by is None
        assert claim.decided_at is None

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


class TestPersonClaimAdmin:
    def test_registered_and_read_only(self):
        model_admin = admin.site._registry[PersonClaim]

        assert not model_admin.has_add_permission(None)
        assert not model_admin.has_change_permission(None)
        assert not model_admin.has_delete_permission(None)

    def test_all_fields_are_readonly(self):
        model_admin = admin.site._registry[PersonClaim]

        for field in ("user", "person", "status", "reason", "decided_by"):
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

    def test_draft_card_cannot_be_claimed(self):
        user = UserFactory()
        person = PersonFactory(status=Status.DRAFT)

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

    def test_repeat_returns_none(self):
        claim = PersonClaimFactory(person=PersonFactory(status=Status.PUBLISHED))

        assert claims.submit_claim(claim.user, claim.person) is None
        assert PersonClaim.objects.count() == 1

    def test_occupied_card_returns_none(self):
        user = UserFactory()
        person = PersonFactory(status=Status.PUBLISHED, is_claimed=True)

        assert claims.submit_claim(user, person) is None

    def test_draft_card_returns_none(self):
        user = UserFactory()
        person = PersonFactory(status=Status.DRAFT)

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

        result = claims.submit_claim(claim.user, claim.person)

        assert result.pk == claim.pk
        assert PersonClaim.objects.count() == 1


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

    def test_draft_card(self):
        claim = PersonClaimFactory(person=PersonFactory(status=Status.DRAFT))

        assert claims.claim_blocker(claim)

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

    def test_draft_card_gets_none(self):
        user = UserFactory()
        person = PersonFactory(status=Status.DRAFT)

        state = claims.claim_state_for(user, person)

        assert state.key == claims.STATE_NONE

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
