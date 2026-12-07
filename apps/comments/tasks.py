"""Celery-задача: письмо автору цели о новом комментарии.

Единственная точка постановки — `enqueue_comment_notification()`:
представление не решает, как ставить задачу. Иначе один путь отправки
стал бы синхронным, а другой фоновым, и поведение зависело бы от того,
откуда пришёл запрос.

`on_commit` живёт в представлении, а не здесь: письмо о комментарии,
который не сохранился, хуже, чем отсутствие письма. Задача выполняется
позже, поэтому проверки «комментарий виден, автор жив» остались
в `notify_target_author()` — состояние могло измениться.

Три попытки и лог после них. Исключение наружу не выходит: комментарий
уже сохранён, и отменять его из-за почты нельзя. Дубликат письма
при потере ответа SMTP принимается осознанно: два письма лучше, чем
ни одного.
"""

import logging

from celery import shared_task

from apps.comments.emails import notify_target_author
from apps.comments.models import Comment

logger = logging.getLogger(__name__)

# Пауза перед повтором удваивается: 60, 120, 240 секунд. Почтовый сервис
# обычно возвращается за это время, а частый повтор только занял бы очередь.
RETRY_BACKOFF = 60


@shared_task(bind=True, max_retries=3)
def send_comment_notification_task(self, comment_id):
    """Отправить автору цели письмо о комментарии.

    `bind=True` нужен ради `self.retry`: без него задача не знает номер
    попытки и повторялась бы бесконечно.
    """
    comment = (
        Comment.objects.filter(pk=comment_id)
        .select_related("author", "content_type")
        .first()
    )
    if comment is None:
        # Комментарий могли удалить физически, пока задача ждала в очереди.
        # Работать не с чем, и падать из-за этого незачем.
        logger.info("Письмо о комментарии #%s пропущено: записи нет", comment_id)
        return

    try:
        notify_target_author(comment)
    except Exception as exc:  # noqa: BLE001 — письмо не должно ронять комментарий
        if self.request.retries >= self.max_retries:
            logger.exception("Письмо о комментарии #%s не ушло", comment_id)
            return
        raise self.retry(
            exc=exc, countdown=RETRY_BACKOFF * 2**self.request.retries
        ) from exc

    logger.info("Письмо о комментарии #%s отправлено", comment_id)


def enqueue_comment_notification(comment) -> bool:
    """Поставить письмо в очередь. `False` — постановка не удалась.

    Ловится не ошибка письма, а недоступность брокера: комментарий уже
    сохранён, и падение Redis не должно отменять действие. Письмо —
    уведомление, а не обещание, которое обязано выполниться.

    При `CELERY_TASK_ALWAYS_EAGER` (dev и тесты) задача выполняется сразу
    в текущем процессе: Redis для разработки не обязателен.
    """
    try:
        send_comment_notification_task.delay(comment.pk)
    except Exception:  # noqa: BLE001 — очередь не должна ронять комментарий
        logger.exception("Письмо о комментарии не поставлено в очередь")
        return False
    return True
