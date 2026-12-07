"""Письмо автору цели о новом комментарии.

Комментарий «слева Макаров» — это вклад в архив, но автор фото, команды
или события видит его, только если сам зашёл на страницу. Письмо
возвращает человека в архив и превращает комментарий в правку.

Автор цели берётся из общей точки `target_author()`: поле автора у фото
и у команды разное, и вторая копия правила назвала бы автором другого
человека.
"""

from django.conf import settings
from django.utils.translation import gettext as _

from apps.core.authors import target_author
from apps.core.emails import send_user_email, site_url


def notify_target_author(comment) -> int:
    """Письмо автору объекта о комментарии. Возвращает число писем.

    Проверки стоят здесь, а не только при постановке задачи: задача
    выполняется позже, и комментарий к этому моменту могли скрыть,
    отклонить или удалить. Письмо о невидимом комментарии хуже, чем
    его отсутствие.

    Письма нет, если писать некому: у цели нет живого автора, автор
    анонимизирован, адрес пуст, или комментарий оставил он сам. Свой
    комментарий на своём фото не новость.

    Ошибку не глотает: `send_user_email` устроен для писем человеку,
    и повтор попытки делает задача. Иначе автор молча не узнает
    о комментарии.
    """
    if comment is None or not comment.is_published or comment.is_deleted:
        return 0
    target = comment.content_object
    if target is None or getattr(target, "is_deleted", False):
        return 0
    author = target_author(target)
    if author is None or not author.is_active or author.is_anonymized:
        return 0
    if not author.email or author.pk == comment.author_id:
        return 0
    return send_user_email(
        subject=_("Новый комментарий: %(target)s") % {"target": target},
        template="comments/email/new_comment_notification.txt",
        context={
            "comment": comment,
            "target": target,
            "target_url": site_url(f"{target.get_absolute_url()}#comments-block"),
            # Подпись, а не `author`: у пользователя без имени `User.__str__`
            # отдаёт email, и адрес комментатора попал бы в письмо.
            "author_label": comment.author_label,
            "contact_email": settings.SPORTMEMO_CONTACT_EMAIL,
        },
        recipient=author.email,
    )
