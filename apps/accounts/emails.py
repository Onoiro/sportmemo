"""Письмо об удалении аккаунта.

Адрес к этому моменту уже стёрт из базы, поэтому получатель приходит
снимком строки из `anonymize_user()`. Письмо — единственное подтверждение
удаления: после него человек не может войти и увидеть состояние аккаунта.

Тема и текст нейтральные: имени в письме нет, `display_name` уже стёрт,
а тащить его в очередь задач незачем — оно персональные данные.
"""

from django.conf import settings
from django.utils.translation import gettext as _

from apps.core.emails import send_user_email


def notify_account_deleted(email):
    """Отправить подтверждение удаления на прежний адрес.

    Ошибку не глотает: `send_user_email` устроен для писем человеку,
    и повтор попытки делает задача. Удаление от этого не отменяется —
    его ставит вызывающий после возврата сервиса.
    """
    return send_user_email(
        subject=_("Аккаунт SportMemo удалён"),
        template="accounts/email/account_deleted.txt",
        context={"contact_email": settings.SPORTMEMO_CONTACT_EMAIL},
        recipient=email,
    )
