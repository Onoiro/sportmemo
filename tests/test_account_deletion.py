"""Тесты удаления аккаунта: анонимизация и её последствия.

Проверяется не факт вызова функции, а состояние базы после неё:
какие поля стёрты, какие связи остались. Удаление строки `User`
невозможно (`PROTECT` на комментариях и журнале), и тесты держат
именно это: архив важнее аккаунта.
"""

import pytest
from allauth.account.models import EmailAddress
from django.contrib import admin
from django.contrib.contenttypes.models import ContentType
from django.core import mail
from django.test import RequestFactory
from django.urls import reverse

from apps.accounts.forms import DeleteAccountForm
from apps.accounts.models import User, UserRole
from apps.accounts.services import anonymize_user
from apps.core.models import Status
from apps.moderation import services
from apps.moderation.models import (
    ModerationAction,
    ModerationActionType,
    PersonClaim,
    PersonClaimStatus,
)
from apps.photos.models import SourceOrigin
from apps.photos.source import source_display
from tests.factories import (
    CommentFactory,
    EventFactory,
    ModeratorFactory,
    PersonClaimFactory,
    PersonFactory,
    PhotoFactory,
    ReportFactory,
    TeamFactory,
    UserFactory,
)

pytestmark = pytest.mark.django_db


class TestDeleteAccountForm:
    def test_checkbox_is_required(self, user):
        form = DeleteAccountForm(data={"password": "test-pass-12345"}, user=user)

        assert not form.is_valid()
        assert "confirm" in form.errors

    def test_wrong_password_is_rejected(self, user):
        form = DeleteAccountForm(data={"confirm": "on", "password": "wrong"}, user=user)

        assert not form.is_valid()
        assert "password" in form.errors

    def test_password_is_required_when_account_has_one(self, user):
        form = DeleteAccountForm(data={"confirm": "on"}, user=user)

        assert not form.is_valid()
        assert "password" in form.errors

    def test_valid_data_passes(self, user):
        form = DeleteAccountForm(
            data={"confirm": "on", "password": "test-pass-12345"}, user=user
        )

        assert form.is_valid()

    def test_password_field_is_hidden_without_usable_password(self, user):
        user.set_unusable_password()
        user.save(update_fields=["password"])

        form = DeleteAccountForm(data={"confirm": "on"}, user=user)

        assert "password" not in form.fields
        assert form.is_valid()


class TestAnonymizeService:
    def test_returns_previous_email(self, user):
        result = anonymize_user(user)

        assert result is not None
        assert result.pk == user.pk
        assert result.email == "user@example.com"

    def test_personal_fields_are_wiped(self, user):
        user.display_name = "Андрей"
        user.save(update_fields=["display_name"])

        anonymize_user(user)
        user.refresh_from_db()

        assert user.email.startswith("deleted-")
        assert user.email.endswith("@invalid")
        assert user.display_name == ""
        assert not user.has_usable_password()
        assert not user.is_active
        assert user.is_anonymized

    def test_rights_are_removed(self, baseball):
        moderator = ModeratorFactory()
        moderator.is_trusted = True
        moderator.save(update_fields=["is_trusted"])
        moderator.groups.create(name="Тестовая группа")

        anonymize_user(moderator)
        moderator.refresh_from_db()

        assert moderator.role == UserRole.USER
        assert not moderator.is_trusted
        assert not moderator.is_staff
        assert not moderator.is_superuser
        assert moderator.moderated_sports.count() == 0
        assert moderator.groups.count() == 0

    def test_person_link_is_removed(self, user):
        person = PersonFactory(created_by=user)
        user.person = person
        user.save(update_fields=["person"])

        anonymize_user(user)
        user.refresh_from_db()

        assert user.person is None
        assert person.__class__.objects.filter(pk=person.pk).exists()

    def test_person_claim_flag_is_cleared(self, user):
        person = PersonFactory(created_by=user, is_claimed=True)
        user.person = person
        user.save(update_fields=["person"])

        anonymize_user(user)
        person.refresh_from_db()

        assert not person.is_claimed

    def test_open_claims_are_closed_without_journal(self, user):
        person = PersonFactory(created_by=user, status=Status.PUBLISHED)
        claim = PersonClaimFactory(user=user, person=person)
        actions_before = ModerationAction.objects.count()

        anonymize_user(user)
        claim.refresh_from_db()

        assert claim.status == PersonClaimStatus.REJECTED
        assert claim.reason == "Аккаунт удалён"
        assert claim.decided_at is not None
        assert claim.decided_by is None
        assert ModerationAction.objects.count() == actions_before

    def test_decided_claim_stays_as_history(self, user):
        person = PersonFactory(created_by=user, status=Status.PUBLISHED)
        claim = PersonClaimFactory(
            user=user, person=person, status=PersonClaimStatus.APPROVED
        )

        anonymize_user(user)
        claim.refresh_from_db()

        assert claim.status == PersonClaimStatus.APPROVED
        assert PersonClaim.objects.filter(pk=claim.pk).exists()

    def test_allauth_email_address_is_deleted(self, user):
        EmailAddress.objects.create(
            user=user, email=user.email, verified=True, primary=True
        )

        anonymize_user(user)

        assert not EmailAddress.objects.filter(user=user).exists()

    def test_related_objects_survive(self, user, baseball):
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        team = TeamFactory(created_by=user, sport=baseball)
        event = EventFactory(created_by=user, sport=baseball)
        comment = CommentFactory(
            author=user,
            content_type=ContentType.objects.get_for_model(photo),
            object_id=photo.pk,
        )
        action = ModerationAction.objects.create(
            moderator=ModeratorFactory(),
            action=ModerationActionType.PUBLISH,
            content_type=ContentType.objects.get_for_model(photo),
            object_id=photo.pk,
        )

        anonymize_user(user)

        photo.refresh_from_db()
        team.refresh_from_db()
        event.refresh_from_db()
        comment.refresh_from_db()
        action.refresh_from_db()
        assert photo.uploaded_by_id == user.pk
        assert team.created_by_id == user.pk
        assert event.created_by_id == user.pk
        assert comment.author_id == user.pk
        assert action.moderator_id is not None

    def test_consents_are_kept(self, user):
        anonymize_user(user)
        user.refresh_from_db()

        assert user.terms_accepted_at is not None
        assert user.privacy_accepted_at is not None
        assert user.consent_pd_version == "2026-10-01"

    def test_second_call_changes_nothing(self, user):
        anonymize_user(user)
        user.refresh_from_db()
        first_email = user.email
        first_at = user.anonymized_at

        assert anonymize_user(user) is None

        user.refresh_from_db()
        assert user.email == first_email
        assert user.anonymized_at == first_at


class TestDeleteAccountPage:
    def test_anonymous_is_sent_to_login(self, client):
        response = client.get(reverse("accounts:delete"))

        assert response.status_code == 302
        assert reverse("account_login") in response["Location"]

    def test_page_explains_what_stays(self, client, user):
        client.force_login(user)

        html = client.get(reverse("accounts:delete")).content.decode()

        assert "безвозвратно" in html
        assert reverse("core:data_deletion") in html

    def test_page_is_closed_from_index(self, client, user):
        client.force_login(user)

        html = client.get(reverse("accounts:delete")).content.decode()

        assert 'name="robots"' in html
        assert "noindex" in html

    def test_superuser_sees_admin_warning(self, client):
        superuser = UserFactory(is_superuser=True, is_staff=True)
        client.force_login(superuser)

        html = client.get(reverse("accounts:delete")).content.decode()

        assert "потеряете вход в админку" in html

    def test_regular_user_sees_no_admin_warning(self, client, user):
        client.force_login(user)

        html = client.get(reverse("accounts:delete")).content.decode()

        assert "потеряете вход в админку" not in html

    def test_page_without_password_asks_only_for_checkbox(self, client, user):
        user.set_unusable_password()
        user.save(update_fields=["password"])
        client.force_login(user)

        html = client.get(reverse("accounts:delete")).content.decode()

        assert 'name="password"' not in html
        assert 'name="confirm"' in html


class TestDeleteAccountFlow:
    def test_successful_delete_anonymizes_and_logs_out(self, client, user):
        client.force_login(user)

        response = client.post(
            reverse("accounts:delete"),
            {"confirm": "on", "password": "test-pass-12345"},
        )

        assert response.status_code == 302
        assert response["Location"] == reverse("core:home")
        user.refresh_from_db()
        assert user.is_anonymized
        # Сессия погашена: профиль снова требует вход.
        profile = client.get(reverse("accounts:profile"))
        assert profile.status_code == 302
        assert reverse("account_login") in profile["Location"]

    def test_success_message_is_shown_on_home(self, client, user):
        client.force_login(user)

        response = client.post(
            reverse("accounts:delete"),
            {"confirm": "on", "password": "test-pass-12345"},
            follow=True,
        )

        assert "Аккаунт удалён" in response.content.decode()

    def test_wrong_password_keeps_account(self, client, user):
        client.force_login(user)

        response = client.post(
            reverse("accounts:delete"),
            {"confirm": "on", "password": "wrong"},
        )

        assert response.status_code == 200
        user.refresh_from_db()
        assert not user.is_anonymized
        assert user.is_active

    def test_missing_checkbox_keeps_account(self, client, user):
        client.force_login(user)

        response = client.post(
            reverse("accounts:delete"),
            {"password": "test-pass-12345"},
        )

        assert response.status_code == 200
        user.refresh_from_db()
        assert not user.is_anonymized

    def test_account_without_password_can_be_deleted(self, client, user):
        user.set_unusable_password()
        user.save(update_fields=["password"])
        client.force_login(user)

        response = client.post(reverse("accounts:delete"), {"confirm": "on"})

        assert response.status_code == 302
        user.refresh_from_db()
        assert user.is_anonymized


class TestAccountLinks:
    """Страница удаления достижима из профиля и из юридического текста.

    Ссылки стоят через `{% url %}`, а не литералом: адрес страницы может
    измениться, а документ и профиль обязаны вести на живую страницу.
    """

    def test_profile_links_to_delete_page(self, client, user):
        client.force_login(user)

        html = client.get(reverse("accounts:profile")).content.decode()

        assert f'href="{reverse("accounts:delete")}"' in html
        assert "Удаление аккаунта" in html

    def test_profile_keeps_delete_block_last(self, client, user):
        """Блок удаления стоит после «Безопасности», а не рядом с ней."""
        client.force_login(user)

        html = client.get(reverse("accounts:profile")).content.decode()

        assert html.index("Безопасность") < html.index("Удаление аккаунта")

    def test_data_deletion_links_to_delete_page(self, client):
        html = client.get(reverse("core:data_deletion")).content.decode()

        assert f'href="{reverse("accounts:delete")}"' in html

    def test_robots_do_not_allow_delete_page(self, client):
        """`noindex` на странице и закрытый раздел в robots.txt.

        Страница живёт под `/accounts/`, который уже закрыт целиком;
        отдельного `Allow` для неё быть не должно — иначе правило
        закрытого раздела перестало бы действовать.
        """
        text = client.get("/robots.txt").content.decode()

        assert "Disallow: /accounts/" in text
        assert "Allow:" not in text


class TestDeletedEmail:
    """Письмо уходит на прежний адрес, а сбой почты не отменяет удаление.

    Адреса в базе после анонимизации нет: получатель приходит снимком
    строки, и тест держит именно это — письмо уходит туда, где человек
    ещё читает, а не на `deleted-…@invalid`.
    """

    def test_letter_goes_to_previous_address(self, client, user):
        client.force_login(user)

        client.post(
            reverse("accounts:delete"),
            {"confirm": "on", "password": "test-pass-12345"},
        )

        assert len(mail.outbox) == 1
        letter = mail.outbox[0]
        assert letter.to == ["user@example.com"]
        assert letter.subject == "Аккаунт SportMemo удалён"
        assert "аккаунт SportMemo удалён" in letter.body
        assert "без указания имени автора" in letter.body
        assert "info@sportmemo.ru" in letter.body

    def test_success_message_promises_the_letter(self, client, user):
        client.force_login(user)

        response = client.post(
            reverse("accounts:delete"),
            {"confirm": "on", "password": "test-pass-12345"},
            follow=True,
        )

        assert "Подтверждение отправлено" in response.content.decode()

    def test_mail_failure_keeps_the_account_deleted(self, client, user, monkeypatch):
        def broken_send_mail(*args, **kwargs):
            raise OSError("smtp is down")

        monkeypatch.setattr("apps.core.emails.send_mail", broken_send_mail)
        client.force_login(user)

        response = client.post(
            reverse("accounts:delete"),
            {"confirm": "on", "password": "test-pass-12345"},
        )

        assert response.status_code == 302
        user.refresh_from_db()
        assert user.is_anonymized
        assert mail.outbox == []

    def test_broker_failure_is_reported_honestly(self, client, user, monkeypatch):
        """Redis недоступен — удаление состоялось, обещания нет."""

        class BrokenTask:
            def delay(self, email):
                raise OSError("redis is down")

        monkeypatch.setattr(
            "apps.accounts.tasks.send_account_deleted_email_task", BrokenTask()
        )
        client.force_login(user)

        response = client.post(
            reverse("accounts:delete"),
            {"confirm": "on", "password": "test-pass-12345"},
            follow=True,
        )

        html = response.content.decode()
        assert "Подтверждение отправить не удалось" in html
        user.refresh_from_db()
        assert user.is_anonymized


class TestPublicFallout:
    """Что видит публика после ухода автора.

    Шаблон комментария печатает автора как есть, а подпись личного архива
    берёт `display_name`. Служебный адрес `deleted-…@invalid` и пустое имя
    не должны попадать ни в текст страницы, ни в письмо по жалобе.
    """

    def test_comment_shows_removed_user(self, user, photo):
        comment = CommentFactory(
            author=user,
            content_type=ContentType.objects.get_for_model(photo),
            object_id=photo.pk,
        )

        anonymize_user(user)

        assert str(comment.author) == "Удалённый пользователь"

    def test_personal_archive_holder_becomes_neutral(self, user, photo):
        user.display_name = "Иван Петров"
        user.save(update_fields=["display_name"])
        photo.source_origin = SourceOrigin.PERSONAL
        photo.save(update_fields=["source_origin"])
        assert source_display(photo).holder == "Иван Петров"

        anonymize_user(user)
        photo.refresh_from_db()

        assert source_display(photo).holder == "Из личного архива автора"

    def test_report_of_anonymized_user_sends_no_letter(
        self,
        user,
        other_user,
        moderator,
        photo,
        django_capture_on_commit_callbacks,
    ):
        """Живой заявитель письмо получает, ушедший — нет.

        Проверка на живом заявителе в том же тесте: без неё «писем нет»
        означало бы и работающую очередь, и сломанную.
        """
        live_report = ReportFactory(reporter=other_user, object_id=photo.pk)
        gone_report = ReportFactory(reporter=user, object_id=photo.pk)
        anonymize_user(user)

        with django_capture_on_commit_callbacks(execute=True):
            assert services.resolve_report(live_report, moderator, "Проверено")
            assert services.resolve_report(gone_report, moderator, "Проверено")

        assert [letter.to for letter in mail.outbox] == [[other_user.email]]


class TestAdminAnonymize:
    """Админка не удаляет строку, а стирает данные.

    Строку `User` с комментарием удалить нельзя (`PROTECT`), и попытка
    уронила бы админку с `ProtectedError`. Запрет `DELETE` и действие
    «Анонимизировать аккаунт» закрывают путь удаления по письму.
    """

    def test_delete_permission_is_denied_even_to_superuser(self, admin_user):
        model_admin = admin.site._registry[User]
        request = RequestFactory().get("/admin/accounts/user/")
        request.user = admin_user

        assert model_admin.has_delete_permission(request) is False

    def test_action_anonymizes_user_with_comment(
        self, client, admin_user, user, baseball
    ):
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        CommentFactory(
            author=user,
            content_type=ContentType.objects.get_for_model(photo),
            object_id=photo.pk,
        )
        client.force_login(admin_user)

        response = client.post(
            reverse("admin:accounts_user_changelist"),
            {
                "action": "anonymize_accounts",
                "_selected_action": [str(user.pk)],
            },
        )

        assert response.status_code == 302
        user.refresh_from_db()
        assert user.is_anonymized
        assert not user.is_active
        # Письмо не отправляется: обращение уже в переписке.
        assert mail.outbox == []

    def test_action_skips_already_anonymized_user(self, client, admin_user, user):
        anonymize_user(user)
        client.force_login(admin_user)

        response = client.post(
            reverse("admin:accounts_user_changelist"),
            {
                "action": "anonymize_accounts",
                "_selected_action": [str(user.pk)],
            },
            follow=True,
        )

        assert response.status_code == 200
        user.refresh_from_db()
        assert user.is_anonymized
