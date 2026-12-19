"""Celery-задачи модерации: письма заявителю и автору уточнения.

Единственная точка постановки у каждого письма:
`enqueue_report_decision_email()`, `enqueue_report_author_email()` и
`enqueue_claim_decision_email()`. Сервис
решений и представление не должны решать, как ставить задачу. Иначе один
путь отправки стал бы синхронным, а другой фоновым, и поведение зависело бы
от того, откуда пришёл запрос.

`on_commit` живёт на стороне сервиса решений, а не здесь: `report_decide`
держит `select_for_update`, а SMTP-соединение занимает секунды. Кроме того,
откат транзакции не должен оставить письмо о решении, которого нет. Письмо
автору уточнения ставится сразу: создание жалобы не блокирует строку.

Три попытки и лог после них. Исключение наружу не выходит: решение уже
принято и записано в журнал, отменять его нельзя, а бесконечный повтор
только занял бы очередь воркера. Дубликат письма при потере ответа SMTP
принимается осознанно: два письма лучше, чем ни одного.
"""

import logging

from celery import shared_task

from apps.moderation.emails import (
    notify_author_report,
    notify_claim_decision,
    notify_reporter_decision,
)
from apps.moderation.models import PersonClaim, Report

logger = logging.getLogger(__name__)

# Пауза перед повтором удваивается: 60, 120, 240 секунд. Почтовый сервис
# обычно возвращается за это время, а частый повтор только занял бы очередь.
RETRY_BACKOFF = 60


def _send_with_retries(task, model, object_id, label, send):
    """Отправить письмо с повторами. Общая часть задач писем.

    Правило «три попытки, потом лог» одно: разойдись оно — одно письмо
    повторялось бы дольше другого без причины. Модель и подпись приходят
    параметрами, потому что жалобы и заявки живут в разных таблицах.
    """
    obj = model.objects.filter(pk=object_id).first()
    if obj is None:
        # Запись могли удалить, пока задача ждала в очереди. Работать
        # не с чем, и падать из-за этого незачем.
        logger.info("%s #%s пропущено: записи нет", label, object_id)
        return

    try:
        send(obj)
    except Exception as exc:  # noqa: BLE001 — письмо не должно ронять решение
        if task.request.retries >= task.max_retries:
            logger.exception("%s #%s не ушло", label, object_id)
            return
        raise task.retry(
            exc=exc, countdown=RETRY_BACKOFF * 2**task.request.retries
        ) from exc

    logger.info("%s #%s отправлено", label, object_id)


@shared_task(bind=True, max_retries=3)
def send_report_decision_email_task(self, report_id):
    """Отправить заявителю письмо о решении жалобы.

    `bind=True` нужен ради `self.retry`: без него задача не знает номер
    попытки и повторялась бы бесконечно.
    """
    _send_with_retries(
        self, Report, report_id, "Письмо по жалобе", notify_reporter_decision
    )


@shared_task(bind=True, max_retries=3)
def send_report_author_email_task(self, report_id):
    """Отправить автору цели письмо об уточнении сведений."""
    _send_with_retries(
        self, Report, report_id, "Письмо по жалобе", notify_author_report
    )


@shared_task(bind=True, max_retries=3)
def send_claim_decision_email_task(self, claim_id):
    """Отправить заявителю письмо о решении по заявке «это я»."""
    _send_with_retries(
        self, PersonClaim, claim_id, "Письмо по заявке", notify_claim_decision
    )


def enqueue_report_decision_email(report) -> None:
    """Поставить письмо заявителю в очередь.

    При `CELERY_TASK_ALWAYS_EAGER` (dev и тесты) задача выполняется сразу
    в текущем процессе: Redis для разработки не обязателен, а поведение
    остаётся тем же.
    """
    send_report_decision_email_task.delay(report.pk)


def enqueue_report_author_email(report) -> None:
    """Поставить письмо автору уточнения в очередь."""
    send_report_author_email_task.delay(report.pk)


def enqueue_claim_decision_email(claim) -> None:
    """Поставить письмо заявителю о решении по заявке в очередь.

    Единственная точка постановки: сервис решения и представление не
    должны решать, как ставить задачу.
    """
    send_claim_decision_email_task.delay(claim.pk)
