"""Письма проекта: общие для каталога, модерации и фото.

Адресаты нужны в двух приложениях, поэтому функция живёт в `core`, а не
в `catalog`: `moderation` тянул бы `catalog` только ради списка адресов.

Здесь стоят рядом два правила с разной обработкой ошибок: письмо модераторам
ошибку глотает, письмо человеку — нет. Разница объясняется в docstring
каждой функции, чтобы её не «упростили» до одной.
"""

import logging

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.sites.models import Site
from django.core.mail import send_mail
from django.db.models import Q
from django.template.loader import render_to_string

from apps.accounts.models import UserRole

logger = logging.getLogger(__name__)


def moderator_emails(sport=None):
    """Адреса активных модераторов и администраторов.

    Берём из базы, а не из настройки: список модераторов меняется, и адрес
    в `.env` разошёлся бы с реальностью.

    `sport=None` — все модераторы: так письмо уходит, когда вид спорта
    у объекта неизвестен, и поведение до появления области не меняется.
    Иначе адресатами становятся администраторы, суперадмины и модераторы
    этого вида спорта: админ должен получать всё, иначе он не узнает
    о проблеме в чужой области.
    """
    User = get_user_model()
    recipients = User.objects.filter(is_active=True).exclude(email="")

    if sport is None:
        recipients = recipients.filter(role__in=[UserRole.MODERATOR, UserRole.ADMIN])
    else:
        recipients = recipients.filter(
            Q(role=UserRole.ADMIN) | Q(is_superuser=True) | Q(moderated_sports=sport)
        )

    return list(recipients.distinct().values_list("email", flat=True))


def site_url(path, request=None):
    """Абсолютный адрес по пути.

    Почтовый клиент не открывает относительные адреса, поэтому адрес
    собирается целиком.

    Есть запрос — адрес строится от его хоста: в dev ссылка из письма
    открывается на `localhost:8000`, а не на боевом домене. Django сам
    проверяет `Host` по `ALLOWED_HOSTS`, и подделанный заголовок адрес
    в письмо не принесёт. Запроса нет (фоновая задача, сервис) — домен
    берётся из `django.contrib.sites`: за сайтом стоит nginx, и адрес
    не должен зависеть от настроек прокси. Протокол в этом случае —
    `https`, как у боевого сайта.

    Функция одна на все письма: модерация, каталог и комментарии не должны
    собирать адрес по-своему, иначе один из них забудет домен из sites
    или отдаст относительный путь, который почтовый клиент не откроет.
    """
    if request is not None:
        return request.build_absolute_uri(path)
    return f"https://{Site.objects.get_current().domain}{path}"


def notify_moderators(subject, template, context, sport=None):
    """Письмо модераторам по шаблону. Никогда не поднимает исключение.

    Падение почты не должно отменять действие пользователя: команда уже
    создана, жалоба уже записана, модератор увидит их в админке. Поэтому
    ошибка логируется и превращается в ноль отправленных писем.

    `sport` — вид спорта объекта: письмо уходит модераторам этой области.
    `None` значит «всем», и это правильный исход для объекта без вида спорта.
    """
    recipients = moderator_emails(sport)
    if not recipients:
        # Модератора ещё нет — это нормальное состояние на старте проекта,
        # но знать о нём нужно: письмо не ушло.
        logger.warning("Письмо «%s» без модераторов: не отправлено", subject)
        return 0

    body = render_to_string(template, context)
    try:
        return send_mail(
            subject=subject,
            message=body,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=recipients,
            fail_silently=False,
        )
    except Exception:  # noqa: BLE001 — почта не должна ронять запрос
        logger.exception("Не удалось отправить письмо «%s»", subject)
        return 0


def send_user_email(subject, template, context, recipient):
    """Письмо человеку. Ошибку не глотает — вызывающий решает, что делать.

    `notify_moderators()` устроен наоборот: там падение почты не должно
    отменять действие пользователя. Здесь письмо — единственный способ
    узнать решение, поэтому сбой уходит наверх: Celery повторит попытку,
    а окончательный провал попадёт в лог. Молча потерять такое письмо
    хуже, чем отправить его дважды.

    Отправитель — `DEFAULT_FROM_EMAIL`: ящика `noreply@` у проекта нет,
    и ответ на письмо должен приходить в рабочий ящик.
    """
    body = render_to_string(template, context)
    return send_mail(
        subject=subject,
        message=body,
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[recipient],
        fail_silently=False,
    )
