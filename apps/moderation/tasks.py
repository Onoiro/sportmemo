"""Celery-задачи модерации: письма заявителю и автору уточнения.

Единственная точка постановки у каждого письма:
`enqueue_report_decision_email()` и `enqueue_report_author_email()`. Сервис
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

from apps.moderation.emails import notify_author_report, notify_reporter_decision
from apps.moderation.models import Report

logger = logging.getLogger(__name__)

# Пауза перед повтором удваивается: 60, 120, 240 секунд. Почтовый сервис
# обычно возвращается за это время, а частый повтор только занял бы очередь.
RETRY_BACKOFF = 60


def _send_with_retries(task, report_id, send):
    """Отправить письмо с повторами. Общая часть двух задач.

    Правило «три попытки, потом лог» одно: разойдись оно — одно письмо
    повторялось бы дольше другого без причины.
    """
    report = Report.objects.filter(pk=report_id).first()
    if report is None:
        # Жалобу могли удалить, пока задача ждала в очереди. Работать
        # не с чем, и падать из-за этого незачем.
        logger.info("Письмо по жалобе #%s пропущено: записи нет", report_id)
        return

    try:
        send(report)
    except Exception as exc:  # noqa: BLE001 — письмо не должно ронять решение
        if task.request.retries >= task.max_retries:
            logger.exception("Письмо по жалобе #%s не ушло", report_id)
            return
        raise task.retry(
            exc=exc, countdown=RETRY_BACKOFF * 2**task.request.retries
        ) from exc

    logger.info("Письмо по жалобе #%s отправлено", report_id)


@shared_task(bind=True, max_retries=3)
def send_report_decision_email_task(self, report_id):
    """Отправить заявителю письмо о решении жалобы.

    `bind=True` нужен ради `self.retry`: без него задача не знает номер
    попытки и повторялась бы бесконечно.
    """
    _send_with_retries(self, report_id, notify_reporter_decision)


@shared_task(bind=True, max_retries=3)
def send_report_author_email_task(self, report_id):
    """Отправить автору цели письмо об уточнении сведений."""
    _send_with_retries(self, report_id, notify_author_report)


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
