"""Анонимизация аккаунта: единственная точка стирания персональных данных.

Удаление строки `User` невозможно и не нужно: `Comment.author`
и `ModerationAction.moderator` объявлены `PROTECT`, и журнал решений
важнее аккаунта. Поэтому «удаление» — это стирание идентифицирующих
полей; строка остаётся якорем для связей.

Сервис ничего не знает о почте: письмо-подтверждение ставится
вызывающим после возврата функции, потому что адрес к этому моменту
уже стёрт из базы, а снимок прежнего адреса возвращается наружу.
"""

import logging
import uuid
from dataclasses import dataclass

from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.accounts.models import UserRole

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class AnonymizedAccount:
    """Снимок стёртых данных, который нужен после записи в базу.

    Email уходит письмом-подтверждением: в базе его уже нет, а обещание
    сообщить об удалении остаётся.
    """

    pk: int
    email: str


def anonymize_user(user) -> AnonymizedAccount | None:
    """Стереть персональные данные аккаунта, сохранив его связи.

    Идемпотентность: повторный вызов возвращает `None` и ничего не меняет.
    Без этой проверки второе нажатие кнопки переписало бы `anonymized_at`
    и снова стёрло бы уже стёртое.

    Права снимаются явно, а не только через `is_active=False`: ушедший
    человек не должен оставаться модератором, даже если вход и так закрыт.
    Согласия (даты и версии) остаются: это доказательство законности
    обработки до отзыва, а без email и имени запись субъекта не
    идентифицирует.

    `EmailAddress` из `allauth` — отдельная таблица, и смена `User.email`
    её не трогает: без явного удаления прежний адрес остался бы в базе
    и находился бы поиском.
    """
    if user.is_anonymized:
        return None

    old_email = user.email
    # Связь с карточкой запоминаем до обнуления: после стирания аккаунта
    # карточка больше не принадлежит ему и должна снова стать свободной.
    person = user.person
    now = timezone.now()
    with transaction.atomic():
        user.email = f"deleted-{uuid.uuid4().hex}@invalid"
        user.display_name = ""
        user.set_unusable_password()
        user.is_active = False
        user.is_staff = False
        user.is_superuser = False
        user.role = UserRole.USER
        user.is_trusted = False
        user.person = None
        user.anonymized_at = now
        user.save(
            update_fields=[
                "email",
                "display_name",
                "password",
                "is_active",
                "is_staff",
                "is_superuser",
                "role",
                "is_trusted",
                "person",
                "anonymized_at",
            ]
        )
        user.moderated_sports.clear()
        user.groups.clear()
        user.user_permissions.clear()

        if person is not None:
            person.is_claimed = False
            person.save(update_fields=["is_claimed", "updated_at"])

        # Импорт внутри функции: allauth нужен только здесь, и модуль
        # моделей не должен зависеть от пакета входа.
        from allauth.account.models import EmailAddress

        EmailAddress.objects.filter(user=user).delete()

        # Открытые заявки закрываются без журнала модератора: это не
        # решение модератора, а следствие удаления аккаунта. `save()`,
        # а не `update()`: история заявки должна сохранить след.
        from apps.moderation.models import PersonClaim, PersonClaimStatus

        for claim in PersonClaim.objects.filter(
            user=user, status=PersonClaimStatus.NEW
        ):
            claim.status = PersonClaimStatus.REJECTED
            claim.reason = str(_("Аккаунт удалён"))
            claim.decided_at = now
            claim.decided_by = None
            claim.save(
                update_fields=[
                    "status",
                    "reason",
                    "decided_at",
                    "decided_by",
                    "updated_at",
                ]
            )

    # Email в лог не пишем: он персональные данные, а номера достаточно,
    # чтобы найти запись.
    logger.info("Аккаунт #%s анонимизирован", user.pk)
    return AnonymizedAccount(pk=user.pk, email=old_email)
