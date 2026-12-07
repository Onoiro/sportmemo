"""Автор объекта: одна точка правила для модерации и комментариев.

Поле автора у моделей разное: у фото `uploaded_by`, у команды и события
`created_by`. Копия правила у каждого вызывающего разошлась бы, и «автор»
в письме и в маршрутизации стал бы разным человеком.
"""

from django.utils.translation import gettext_lazy as _


def target_author(obj):
    """Автор цели: у фото `uploaded_by`, у команды и события `created_by`.

    Поля разные, поэтому правило одно на три модели, а не три копии
    у вызывающего кода: маршрутизация и письмо автору обязаны понимать
    «автор» одинаково.
    """
    if obj is None:
        return None
    author = getattr(obj, "uploaded_by", None)
    if author is None:
        author = getattr(obj, "created_by", None)
    return author


def user_label(user) -> str:
    """Публичная подпись пользователя без email.

    `User.__str__` отдаёт email, когда `display_name` пуст, а имя при
    регистрации необязательно: на публичной странице и в письме это
    утечка адреса. Анонимизированный аккаунт подписан нейтрально —
    иначе в подписи осталось бы прежнее имя или служебный адрес.
    """
    if user.is_anonymized:
        return str(_("Удалённый пользователь"))
    return user.display_name or str(_("Пользователь"))
