"""Строки блока согласий в профиле.

Сравнение принятой версии с текущей живёт здесь, а не в шаблоне:
текущая версия — настройка, и шаблон не должен знать, откуда она берётся.
"""

from dataclasses import dataclass
from datetime import datetime

from django.conf import settings
from django.urls import reverse
from django.utils.translation import gettext_lazy as _

from apps.accounts.models import User


@dataclass(frozen=True)
class ConsentRow:
    """Один документ: подпись, ссылка, дата и обе версии."""

    title: str
    url: str
    accepted_at: datetime | None
    accepted_version: str
    current_version: str

    @property
    def is_outdated(self) -> bool:
        """Принята ли версия, отличная от текущей.

        Пустая версия значит «неизвестно», а не «устарело»: у аккаунтов,
        заведённых до появления поля, сравнивать нечего.
        """
        if not self.accepted_version:
            return False
        return self.accepted_version != self.current_version


def consent_rows(user: User) -> list[ConsentRow]:
    """Согласия пользователя для профиля, в порядке документов."""
    privacy_url = reverse("core:privacy")
    return [
        ConsentRow(
            title=_("Пользовательское соглашение"),
            url=reverse("core:terms"),
            accepted_at=user.terms_accepted_at,
            accepted_version=user.terms_accepted_version,
            current_version=settings.SPORTMEMO_TERMS_VERSION,
        ),
        ConsentRow(
            title=_("Политика конфиденциальности"),
            url=privacy_url,
            accepted_at=user.privacy_accepted_at,
            accepted_version=user.privacy_accepted_version,
            current_version=settings.SPORTMEMO_PRIVACY_POLICY_VERSION,
        ),
        ConsentRow(
            title=_("Обработка персональных данных"),
            url=f"{privacy_url}#consent",
            accepted_at=user.consent_pd_at,
            accepted_version=user.consent_pd_version,
            current_version=settings.SPORTMEMO_CONSENT_PD_VERSION,
        ),
    ]
