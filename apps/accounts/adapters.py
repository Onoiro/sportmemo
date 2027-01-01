"""Адаптеры django-allauth."""

import logging

from allauth.account.adapter import DefaultAccountAdapter
from django.conf import settings

logger = logging.getLogger(__name__)


class AccountAdapter(DefaultAccountAdapter):
    """Адаптер проекта.

    Отличия от стандартного:

    - при регистрации пользователю проставляется роль по умолчанию
      (обычный пользователь), чтобы роль никогда не оставалась пустой;
    - сбой отправки письма не роняет запрос (P5-17, см. `send_mail`).
    """

    def is_open_for_signup(self, request):
        """Открыта ли регистрация.

        В allauth 65 настройки `ACCOUNT_ALLOW_REGISTRATION` нет: точка
        выключения — этот метод (`allauth/account/mixins.py`). Своё имя
        настройки не конфликтует с пространством `ACCOUNT_*` пакета.
        """
        return settings.SPORTMEMO_SIGNUP_OPEN

    def save_user(self, request, user, form, commit=True):
        user = super().save_user(request, user, form, commit=False)
        from apps.accounts.models import UserRole

        if not user.role:
            user.role = UserRole.USER
        if commit:
            user.save()
        return user

    def send_mail(self, template_prefix: str, email: str, context: dict) -> None:
        """Отправить письмо allauth, не роняя запрос при сбое почты.

        Родной `send_mail()` вызывает `msg.send()` без обработки ошибок.
        При `ACCOUNT_EMAIL_VERIFICATION="mandatory"` вход с
        неподтверждённым адресом синхронно шлёт письмо подтверждения,
        поэтому недоступный SMTP ронял POST входа с 500 (P5-17, найдено
        на стейдже, где хостер закрыл исходящие порты).

        Ошибка логируется и не уходит наружу: страница «проверьте почту»
        остаётся правдой, человек не застревает на белом экране, а сбой
        виден в логах. Сюда идут только письма самого allauth; письма
        проекта идут через `apps/core/emails.py`, где правила другие.
        """
        try:
            super().send_mail(template_prefix, email, context)
        except Exception:
            logger.exception(
                "Не удалось отправить письмо allauth «%s» на %s",
                template_prefix,
                email,
            )
