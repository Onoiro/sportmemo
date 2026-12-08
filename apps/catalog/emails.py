"""Письма каталога: уведомления модераторам.

Общая часть (список адресатов, абсолютные адреса и отправка) живёт
в `apps/core/emails.py`: те же адресаты нужны жалобам. Здесь остаётся
только текст о новой команде или событии.

Ссылки в письме абсолютные: почтовый клиент относительный путь
не открывает. `request` передаётся, когда он есть, — тогда в dev адрес
ведёт на `localhost:8000`, а не на боевой домен.
"""

from django.urls import reverse
from django.utils.translation import gettext as _

from apps.core.emails import notify_moderators, site_url


def notify_moderators_new_team(team, request=None):
    """Сообщить модераторам о новой команде.

    Никогда не поднимает исключение: падение почты не должно отменять
    создание команды — она уже сохранена, а модератор увидит её в админке.
    """
    return notify_moderators(
        subject=_("Новая команда: %(name)s") % {"name": team.name},
        template="catalog/email/new_team_notification.txt",
        context={
            "team": team,
            "team_url": site_url(team.get_absolute_url(), request),
            "admin_url": site_url(
                reverse("admin:catalog_team_change", args=[team.pk]), request
            ),
        },
        sport=team.sport,
    )


def notify_moderators_new_event(event, request=None):
    """Сообщить модераторам о новом событии.

    То же правило, что у команды: ошибка SMTP не отменяет создание,
    а адресаты берутся из базы.
    """
    return notify_moderators(
        subject=_("Новое событие: %(name)s") % {"name": event.name},
        template="catalog/email/new_event_notification.txt",
        context={
            "event": event,
            "event_url": site_url(event.get_absolute_url(), request),
            "admin_url": site_url(
                reverse("admin:catalog_event_change", args=[event.pk]), request
            ),
        },
        sport=event.sport,
    )
