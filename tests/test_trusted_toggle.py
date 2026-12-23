"""Статус доверенного автора: право, сервис, кнопка и профиль.

Доверие даёт автопубликацию своих объектов, поэтому правило строгое:
менять его может модератор или суперадмин, но только другому человеку.
Тесты держат это правило вместе с журналом изменений и профилем.
"""

import pytest
from django.contrib.admin.models import CHANGE, LogEntry
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied
from django.urls import reverse
from django.utils import timezone

from apps.core.models import Status
from apps.moderation import users
from apps.moderation.services import initial_status_for

pytestmark = pytest.mark.django_db

PROFILE_URL = reverse("accounts:profile")


def detail_url(user):
    return reverse("moderation:user_detail", args=[user.pk])


def trust_url(user):
    return reverse("moderation:user_trust", args=[user.pk])


def make_anonymized(user):
    user.email = "deleted-1@invalid"
    user.anonymized_at = timezone.now()
    user.save(update_fields=["email", "anonymized_at"])
    return user


class TestCanChangeTrust:
    """Право одно на все входы: сервис, представление и шаблон."""

    def test_moderator_can_change_another(self, moderator, user):
        assert users.can_change_trust(moderator, user) is True

    def test_admin_can_change_another(self, admin_user, user):
        assert users.can_change_trust(admin_user, user) is True

    def test_moderator_cannot_change_self(self, moderator):
        assert users.can_change_trust(moderator, moderator) is False

    def test_admin_cannot_change_self(self, admin_user):
        # В интерфейсе себе не меняет даже суперадмин: админка остаётся
        # местом, где он по-прежнему может всё.
        assert users.can_change_trust(admin_user, admin_user) is False

    def test_plain_user_cannot_change_another(self, user, other_user):
        assert users.can_change_trust(user, other_user) is False

    def test_anonymized_target_is_refused(self, moderator, user):
        assert users.can_change_trust(moderator, make_anonymized(user)) is False

    def test_guest_is_refused(self, user):
        assert users.can_change_trust(None, user) is False
        assert users.can_change_trust(AnonymousUser(), user) is False


class TestSetTrusted:
    """Сервис: флаг, журнал и идемпотентность."""

    def test_grants_trust_and_writes_journal(self, moderator, user):
        assert users.set_trusted(user, moderator, True) is True

        user.refresh_from_db()
        assert user.is_trusted is True
        entry = LogEntry.objects.get()
        assert entry.user_id == moderator.pk
        assert entry.action_flag == CHANGE
        assert entry.object_id == str(user.pk)
        assert "выдан статус доверенного автора" in str(entry.change_message)

    def test_revokes_trust_and_writes_journal(self, moderator, user):
        user.is_trusted = True
        user.save(update_fields=["is_trusted"])

        assert users.set_trusted(user, moderator, False) is True

        user.refresh_from_db()
        assert user.is_trusted is False
        entry = LogEntry.objects.get()
        assert "снят статус доверенного автора" in str(entry.change_message)

    def test_same_value_returns_false_and_keeps_journal_empty(self, moderator, user):
        assert users.set_trusted(user, moderator, False) is False
        assert LogEntry.objects.count() == 0

    def test_refuses_without_right(self, user, other_user):
        with pytest.raises(PermissionDenied):
            users.set_trusted(other_user, user, True)

        other_user.refresh_from_db()
        assert other_user.is_trusted is False
        assert LogEntry.objects.count() == 0


class TestTrustPost:
    """POST-адрес выдачи и снятия доверия."""

    def test_moderator_grants_trust(self, client, moderator, user):
        client.force_login(moderator)

        response = client.post(trust_url(user), {"trusted": "1"})

        assert response.status_code == 302
        assert response["Location"] == detail_url(user)
        user.refresh_from_db()
        assert user.is_trusted is True
        entry = LogEntry.objects.get()
        assert entry.user_id == moderator.pk
        assert "выдан статус доверенного автора" in str(entry.change_message)

    def test_moderator_revokes_trust(self, client, moderator, user):
        user.is_trusted = True
        user.save(update_fields=["is_trusted"])
        client.force_login(moderator)

        response = client.post(trust_url(user), {"trusted": "0"})

        assert response.status_code == 302
        assert response["Location"] == detail_url(user)
        user.refresh_from_db()
        assert user.is_trusted is False
        entry = LogEntry.objects.get()
        assert "снят статус доверенного автора" in str(entry.change_message)

    def test_repeat_same_value_does_not_add_journal(self, client, moderator, user):
        client.force_login(moderator)
        client.post(trust_url(user), {"trusted": "1"})
        assert LogEntry.objects.count() == 1

        response = client.post(trust_url(user), {"trusted": "1"})

        assert response.status_code == 302
        user.refresh_from_db()
        assert user.is_trusted is True
        assert LogEntry.objects.count() == 1

    def test_next_returns_to_account_page(self, client, moderator, user):
        client.force_login(moderator)

        response = client.post(
            trust_url(user), {"trusted": "1", "next": detail_url(user)}
        )

        assert response.status_code == 302
        assert response["Location"] == detail_url(user)

    def test_self_change_gets_403(self, client, moderator):
        client.force_login(moderator)

        response = client.post(trust_url(moderator), {"trusted": "1"})

        assert response.status_code == 403
        moderator.refresh_from_db()
        assert moderator.is_trusted is False
        assert LogEntry.objects.count() == 0

    def test_plain_user_gets_403(self, client, user, other_user):
        client.force_login(user)

        response = client.post(trust_url(other_user), {"trusted": "1"})

        assert response.status_code == 403
        other_user.refresh_from_db()
        assert other_user.is_trusted is False

    def test_anonymous_is_redirected_to_login(self, client, user):
        response = client.post(trust_url(user), {"trusted": "1"})

        assert response.status_code == 302
        assert reverse("account_login") in response["Location"]
        user.refresh_from_db()
        assert user.is_trusted is False

    def test_anonymized_target_gets_404(self, client, moderator, user):
        make_anonymized(user)
        client.force_login(moderator)

        response = client.post(trust_url(user), {"trusted": "1"})

        assert response.status_code == 404
        user.refresh_from_db()
        assert user.is_trusted is False

    def test_unknown_value_gets_400(self, client, moderator, user):
        client.force_login(moderator)

        response = client.post(trust_url(user), {"trusted": "abc"})

        assert response.status_code == 400
        user.refresh_from_db()
        assert user.is_trusted is False
        assert LogEntry.objects.count() == 0

    def test_missing_target_gets_404(self, client, moderator):
        client.force_login(moderator)

        response = client.post(
            reverse("moderation:user_trust", args=[999999]),
            {"trusted": "1"},
        )

        assert response.status_code == 404


class TestTrustButton:
    """Кнопка на странице аккаунта: шаблон получает готовый флаг."""

    def test_button_is_shown_for_another_user(self, client, moderator, user):
        client.force_login(moderator)

        html = client.get(detail_url(user)).content.decode()

        assert "Сделать доверенным" in html
        assert trust_url(user) in html

    def test_button_is_shown_as_revoke_for_trusted(self, client, moderator, user):
        user.is_trusted = True
        user.save(update_fields=["is_trusted"])
        client.force_login(moderator)

        html = client.get(detail_url(user)).content.decode()

        assert "Снять доверие" in html
        assert 'value="0"' in html

    def test_button_is_hidden_on_own_page(self, client, moderator):
        client.force_login(moderator)

        html = client.get(detail_url(moderator)).content.decode()

        assert "Сделать доверенным" not in html
        assert "Снять доверие" not in html

    def test_button_is_hidden_for_anonymized_account(self, client, moderator, user):
        make_anonymized(user)
        client.force_login(moderator)

        html = client.get(detail_url(user)).content.decode()

        assert "Сделать доверенным" not in html
        assert "Снять доверие" not in html


class TestTrustedInProfile:
    """Статус в профиле: строка и пояснение только у доверенного."""

    def test_trusted_user_sees_status_and_explanation(self, client, trusted_user):
        client.force_login(trusted_user)

        html = client.get(PROFILE_URL).content.decode()

        assert "Доверенный автор" in html
        assert "публикуются сразу, без проверки модератором" in html

    def test_plain_user_sees_nothing_about_trust(self, client, user):
        client.force_login(user)

        html = client.get(PROFILE_URL).content.decode()

        assert "Доверенный автор" not in html
        assert "без проверки модератором" not in html


class TestTrustAffectsStatus:
    """Выданное через страницу доверие меняет правило статуса."""

    def test_granted_trust_publishes_new_photos_right_away(
        self, client, moderator, user
    ):
        assert initial_status_for(user) == Status.DRAFT
        client.force_login(moderator)

        client.post(trust_url(user), {"trusted": "1"})

        user.refresh_from_db()
        assert user.is_trusted is True
        assert initial_status_for(user) == Status.PUBLISHED
