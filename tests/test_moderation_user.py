"""Тесты служебной страницы аккаунта для модератора.

Страница закрыта ролью, а не областью: у пользователя нет вида спорта.
Но объекты пользователя показываются с учётом области модератора, иначе
через страницу аккаунта раскрылся бы чужой черновик. Проверки держат
это правило вместе со счётчиками и числом запросов.
"""

import pytest
from allauth.account.models import EmailAddress
from django.contrib.contenttypes.models import ContentType
from django.db import connection
from django.test import RequestFactory
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from apps.catalog.models import Team
from apps.core.models import Status
from apps.moderation import users
from apps.moderation.models import PersonClaimStatus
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


def user_url(user):
    return reverse("moderation:user_detail", args=[user.pk])


def verified_email(user):
    EmailAddress.objects.create(
        user=user, email=user.email, primary=True, verified=True
    )


class TestAccess:
    def test_anonymous_is_redirected_to_login(self, client, user):
        response = client.get(user_url(user))
        assert response.status_code == 302
        assert reverse("account_login") in response["Location"]

    def test_plain_user_gets_403(self, client, user, other_user):
        client.force_login(other_user)
        assert client.get(user_url(user)).status_code == 403

    def test_moderator_gets_200(self, client, moderator, user):
        client.force_login(moderator)
        assert client.get(user_url(user)).status_code == 200

    def test_missing_user_gets_404(self, client, moderator):
        client.force_login(moderator)
        assert (
            client.get(reverse("moderation:user_detail", args=[999999])).status_code
            == 404
        )

    def test_page_is_noindex_and_not_cached(self, client, moderator, user):
        client.force_login(moderator)
        response = client.get(user_url(user))
        assertContains = response.content.decode()
        assert "noindex" in assertContains
        assert "nofollow" in assertContains
        assert "no-store" in response["Cache-Control"]


class TestSummary:
    def test_shows_identity_and_facts(self, client, moderator, baseball):
        target = UserFactory(
            email="target@example.com",
            display_name="Пётр",
            is_trusted=True,
        )
        verified_email(target)
        person = PersonFactory(
            first_name="Пётр", last_name="Иванов", status=Status.PUBLISHED
        )
        target.person = person
        target.save(update_fields=["person"])

        client.force_login(moderator)
        response = client.get(user_url(target))
        content = response.content.decode()

        assert "Пётр" in content
        assert "target@example.com" in content
        assert "mailto:target@example.com" in content
        assert "email подтверждён" in content
        assert person.public_name in content
        assert person.get_absolute_url() in content
        assert "Доверенный автор" in content

    def test_unverified_email_is_reported(self, client, moderator, user):
        client.force_login(moderator)
        response = client.get(user_url(user))
        assert "email не подтверждён" in response.content.decode()

    def test_scope_label_for_moderator_target(self, client, moderator, baseball):
        target = ModeratorFactory(
            email="scope@example.com", moderated_sports=[baseball]
        )
        client.force_login(moderator)
        response = client.get(user_url(target))
        assert "Бейсбол" in response.content.decode()

    def test_anonymized_account_hides_email(self, client, moderator, user):
        user.email = "deleted-1@invalid"
        user.anonymized_at = timezone.now()
        user.save(update_fields=["email", "anonymized_at"])
        client.force_login(moderator)
        response = client.get(user_url(user))
        content = response.content.decode()
        assert "Аккаунт удалён" in content
        assert "deleted-1@invalid" not in content
        assert "mailto:" not in content


class TestLists:
    def test_claims_show_public_name_and_last_name(self, client, moderator, user):
        person = PersonFactory(
            first_name="Иван",
            last_name="Смирнов",
            status=Status.PUBLISHED,
            name_visibility="first_name_only",
        )
        decider = UserFactory(email="decider@example.com", display_name="Решил")
        PersonClaimFactory(
            user=user,
            person=person,
            status=PersonClaimStatus.REJECTED,
            reason="Это не ваша карточка.",
            decided_by=decider,
            decided_at=timezone.now(),
        )
        client.force_login(moderator)
        response = client.get(user_url(user))
        content = response.content.decode()
        assert "Иван" in content
        assert "Фамилия: Смирнов" in content
        assert "отклонена" in content
        assert "Это не ваша карточка." in content
        assert "Решил" in content

    def test_published_photo_visible_to_foreign_moderator(
        self, client, user, softball, baseball
    ):
        photo = PhotoFactory(
            uploaded_by=user, sport=baseball, title="Финал", status=Status.PUBLISHED
        )
        foreign = ModeratorFactory(
            email="softball-mod@example.com", moderated_sports=[softball]
        )
        client.force_login(foreign)
        response = client.get(user_url(user))
        content = response.content.decode()
        assert "Финал" in content
        assert photo.get_absolute_url() in content

    def test_draft_photo_visible_only_to_own_scope(
        self, client, user, baseball, softball
    ):
        draft = PhotoFactory(
            uploaded_by=user, sport=baseball, title="Черновик", status=Status.DRAFT
        )
        own = ModeratorFactory(
            email="baseball-mod@example.com", moderated_sports=[baseball]
        )
        foreign = ModeratorFactory(
            email="softball-mod@example.com", moderated_sports=[softball]
        )

        client.force_login(own)
        response = client.get(user_url(user))
        content = response.content.decode()
        assert "Черновик" in content
        assert reverse("photos:photo_edit", args=[draft.pk]) in content

        client.force_login(foreign)
        response = client.get(user_url(user))
        content = response.content.decode()
        assert "Черновик" not in content

    def test_deleted_photo_has_no_link(self, client, moderator, user, baseball):
        photo = PhotoFactory(uploaded_by=user, sport=baseball, title="Удалённое фото")
        photo.soft_delete(reason="удалено")
        client.force_login(moderator)
        response = client.get(user_url(user))
        content = response.content.decode()
        assert "Удалённое фото" in content
        assert "Удалено" in content
        assert photo.get_absolute_url() not in content
        assert reverse("photos:photo_edit", args=[photo.pk]) not in content

    def test_hidden_comment_and_foreign_draft_target(
        self, client, user, baseball, softball
    ):
        photo = PhotoFactory(uploaded_by=user, sport=softball)
        CommentFactory(
            author=user,
            text="Скрытый текст",
            status=Status.HIDDEN,
            content_type=ContentType.objects.get_for_model(photo),
            object_id=photo.pk,
        )

        foreign_team = Team.objects.create(
            sport=baseball,
            name="Чужая команда",
            city="Москва",
            created_by=user,
            status=Status.DRAFT,
        )
        CommentFactory(
            author=user,
            text="Про черновик",
            content_type=ContentType.objects.get_for_model(Team),
            object_id=foreign_team.pk,
        )

        foreign = ModeratorFactory(
            email="softball-mod@example.com", moderated_sports=[softball]
        )
        client.force_login(foreign)
        response = client.get(user_url(user))
        content = response.content.decode()
        assert "Скрытый текст" in content
        assert "скрыто" in content
        assert "Про черновик" in content
        assert reverse("catalog:team_update", args=[foreign_team.slug]) not in content

    def test_reports_teams_and_events(self, client, moderator, user, baseball):
        photo = PhotoFactory(uploaded_by=user, sport=baseball)
        ReportFactory(
            reporter=user,
            content_type=ContentType.objects.get_for_model(photo),
            object_id=photo.pk,
            reason="wrong_data",
        )
        TeamFactory(
            created_by=user, sport=baseball, name="Моя команда", status=Status.PUBLISHED
        )
        event = EventFactory(
            created_by=user,
            sport=baseball,
            name="Мой турнир",
            status=Status.PUBLISHED,
        )
        client.force_login(moderator)
        response = client.get(user_url(user))
        content = response.content.decode()
        assert "неверные данные" in content
        assert "Моя команда" in content
        assert event.get_absolute_url() in content

    def test_report_with_deleted_target_does_not_fail(
        self, client, moderator, user, baseball
    ):
        photo = PhotoFactory(uploaded_by=user, sport=baseball, title="Старое")
        photo.soft_delete(reason="удалено")
        ReportFactory(
            reporter=user,
            content_type=ContentType.objects.get_for_model(photo),
            object_id=photo.pk,
            reason="copyright",
        )
        client.force_login(moderator)
        response = client.get(user_url(user))
        content = response.content.decode()
        assert "нарушение авторских прав" in content
        assert "объект удалён" in content


class TestQueryCount:
    def test_number_of_queries_does_not_grow(self, client, moderator, user, baseball):
        for index in range(3):
            PersonClaimFactory(
                user=user,
                person=PersonFactory(first_name=f"Имя{index}", status=Status.PUBLISHED),
            )
            photo = PhotoFactory(uploaded_by=user, sport=baseball)
            CommentFactory(
                author=user,
                content_type=ContentType.objects.get_for_model(photo),
                object_id=photo.pk,
            )
            ReportFactory(
                reporter=user,
                content_type=ContentType.objects.get_for_model(photo),
                object_id=photo.pk,
            )

        client.force_login(moderator)
        with CaptureQueriesContext(connection) as queries:
            response = client.get(user_url(user))
        assert response.status_code == 200
        assert len(queries) <= 20, [q["sql"] for q in queries]


class TestAccountUrl:
    """Ссылка на аккаунт: одно правило для очередей, страниц и админки."""

    def test_account_url_points_to_detail(self, user):
        assert users.account_url(user) == reverse(
            "moderation:user_detail", args=[user.pk]
        )

    def test_anonymized_account_has_no_url(self, user):
        user.anonymized_at = timezone.now()
        assert users.account_url(user) == ""

    def test_missing_user_has_no_url(self):
        assert users.account_url(None) == ""

    def test_guest_gets_no_url_without_queries(self, user):
        request = RequestFactory().get("/")
        with CaptureQueriesContext(connection) as queries:
            url = users.moderator_account_url(request, user)

        assert url == ""
        assert len(queries) == 0

    def test_plain_user_gets_no_url_without_queries(self, user, other_user):
        request = RequestFactory().get("/")
        request.user = other_user
        with CaptureQueriesContext(connection) as queries:
            url = users.moderator_account_url(request, user)

        assert url == ""
        assert len(queries) == 0

    def test_moderator_gets_url(self, moderator, user):
        request = RequestFactory().get("/")
        request.user = moderator

        assert users.moderator_account_url(request, user) == reverse(
            "moderation:user_detail", args=[user.pk]
        )
