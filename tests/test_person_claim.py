"""Тесты заявки «это я»: модель, уникальность, история, админка."""

import pytest
from django.contrib import admin
from django.db import IntegrityError, transaction

from apps.core.models import Status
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
