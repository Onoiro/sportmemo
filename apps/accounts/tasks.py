"""Celery-задача: подтверждение удаления аккаунта.

Единственная точка постановки — `enqueue_account_deleted_email()`:
представление не решает, как ставить задачу, иначе один путь отправки
стал бы синхронным, а другой фоновым.

`on_commit` здесь не нужен: `anonymize_user()` коммитит свою транзакцию
сама, и письмо ставится уже после её возврата.

Три попытки и лог после них. Исключение наружу не выходит: аккаунт
уже удалён, и отменять это из-за почты нельзя — удаление право человека,
а не услуга. Дубликат письма при потере ответа SMTP принимается
осознанно: два письма лучше, чем ни одного.
"""

import logging

from celery import shared_task

from apps.accounts.emails import notify_account_deleted

logger = logging.getLogger(__name__)

# Пауза перед повтором удваивается: 60, 120, 240 секунд. Почтовый сервис
# обычно возвращается за это время, а частый повтор только занял бы очередь.
RETRY_BACKOFF = 60


@shared_task(bind=True, max_retries=3)
def send_account_deleted_email_task(self, email):
    """Отправить подтверждение удаления на прежний адрес.

    `bind=True` нужен ради `self.retry`: без него задача не знает номер
    попытки и повторялась бы бесконечно.
    """
    try:
        notify_account_deleted(email)
    except Exception as exc:  # noqa: BLE001 — письмо не должно ронять удаление
        if self.request.retries >= self.max_retries:
            # Адрес в лог не пишем: он персональные данные, а факта сбоя
            # достаточно, чтобы найти письмо по времени.
            logger.exception("Письмо об удалении аккаунта не ушло")
            return
        raise self.retry(
            exc=exc, countdown=RETRY_BACKOFF * 2**self.request.retries
        ) from exc

    logger.info("Письмо об удалении аккаунта отправлено")


def enqueue_account_deleted_email(email) -> bool:
    """Поставить письмо в очередь. `False` — постановка не удалась.

    Ловится не ошибка письма, а недоступность брокера: аккаунт уже удалён,
    и падение Redis не должно отменять действие. Вызывающий по `False`
    скажет человеку честно, что подтверждение не отправлено, вместо
    обещания, которое может не выполниться.

    При `CELERY_TASK_ALWAYS_EAGER` (dev и тесты) задача выполняется сразу
    в текущем процессе: Redis для разработки не обязателен.
    """
    try:
        send_account_deleted_email_task.delay(email)
    except Exception:  # noqa: BLE001 — очередь не должна ронять удаление
        logger.exception("Письмо об удалении аккаунта не поставлено в очередь")
        return False
    return True
