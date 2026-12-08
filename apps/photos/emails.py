"""Письма фото: уведомления модераторам.

Общая часть (список адресатов, абсолютные адреса и отправка) живёт
в `apps/core/emails.py`: те же адресаты нужны каталогу и жалобам.
Здесь остаётся только текст о повторной отправке отклонённого фото.

Ссылки абсолютные: почтовый клиент относительный путь не открывает.
"""

from django.urls import reverse
from django.utils.translation import gettext as _

from apps.core.emails import notify_moderators, site_url


def notify_moderators_resubmitted(photo, request=None):
    """Сообщить модераторам, что автор вернул отклонённое фото.

    Никогда не поднимает исключение: падение почты не должно отменять
    действие автора — фото уже в очереди, и модератор увидит его там.
    Адресаты — модераторы вида спорта объекта.

    `request` нужен только для абсолютных адресов: без него берётся домен
    из `django.contrib.sites`, и в dev письмо вело бы на боевой сайт.
    """
    return notify_moderators(
        subject=_("Фото на повторной проверке: %(title)s") % {"title": photo},
        template="photos/email/resubmitted_notification.txt",
        context={
            "photo": photo,
            "photo_url": site_url(photo.get_absolute_url(), request),
            "queue_url": site_url(reverse("moderation:queue"), request),
        },
        sport=photo.sport,
    )
