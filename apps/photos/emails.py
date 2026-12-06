"""Письма фото: уведомления модераторам.

Общая часть (список адресатов и отправка) живёт в `apps/core/emails.py`:
те же адресаты нужны каталогу и жалобам. Здесь остаётся только текст
о повторной отправке отклонённого фото.
"""

from django.urls import reverse
from django.utils.translation import gettext as _

from apps.core.emails import notify_moderators


def notify_moderators_resubmitted(photo):
    """Сообщить модераторам, что автор вернул отклонённое фото.

    Никогда не поднимает исключение: падение почты не должно отменять
    действие автора — фото уже в очереди, и модератор увидит его там.
    Адресаты — модераторы вида спорта объекта.
    """
    return notify_moderators(
        subject=_("Фото на повторной проверке: %(title)s") % {"title": photo},
        template="photos/email/resubmitted_notification.txt",
        context={
            "photo": photo,
            "photo_url": photo.get_absolute_url(),
            "queue_url": reverse("moderation:queue"),
        },
        sport=photo.sport,
    )
