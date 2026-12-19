"""Письма модерации: новая жалоба, решение по ней, уточнение автору и дайджест.

О новых комментариях не пишем: при выключенной премодерации это поток писем.
О новых командах, событиях и повторной отправке фото — тоже: их собирает
ежедневный дайджест, а мгновенное письмо на каждый объект дублировало бы
очередь. Жалоба — другое дело: её приходит мало, и она требует решения
человека, поэтому о новой жалобе письмо уходит сразу.

Письмо модераторам сбой глотает, письма человеку (заявителю, автору
уточнения, получателю дайджеста) — нет. Разница объясняется в docstring
каждой функции.
"""

from django.conf import settings
from django.urls import reverse
from django.utils.translation import gettext as _

from apps.core.emails import notify_moderators, send_user_email, site_url
from apps.moderation.digest import digest_subject
from apps.moderation.models import PersonClaimStatus
from apps.moderation.reports import target_author

# Маршрут формы правки цели и поле, по которому строится адрес. Строки,
# а не `ContentType`-запрос: письмо автору и так идёт фоном, а лишний
# запрос в нём не нужен.
EDIT_ROUTES = {
    ("photos", "photo"): ("photos:photo_edit", "pk"),
    ("catalog", "team"): ("catalog:team_update", "slug"),
    ("catalog", "event"): ("catalog:event_update", "slug"),
}


def _reports_url(request=None):
    """Абсолютный адрес списка жалоб."""
    return site_url(reverse("moderation:reports"), request)


def _edit_url(target):
    """Абсолютный адрес формы правки цели. Нет маршрута — пустая строка.

    Модель вне списка правки (например, удалённая цель) не должна ронять
    письмо: автор прочитает текст и без ссылки.
    """
    if target is None:
        return ""
    meta = getattr(target, "_meta", None)
    if meta is None:
        return ""
    route = EDIT_ROUTES.get((meta.app_label, meta.model_name))
    if route is None:
        return ""
    name, field = route
    return site_url(reverse(name, args=[getattr(target, field)]))


def notify_moderators_new_report(report, request=None):
    """Сообщить модераторам о новой жалобе.

    Ссылка ведёт на страницу разбора в интерфейсе, а не в админку:
    модераторы проекта работают с телефона, и админка на маленьком
    экране неудобна.

    Никогда не поднимает исключение: падение почты не отменяет создание
    жалобы — она уже записана, а модератор увидит её в списке.
    """
    return notify_moderators(
        subject=_("Жалоба на объект: %(reason)s")
        % {"reason": report.get_reason_display()},
        template="moderation/email/new_report_notification.txt",
        context={
            "report": report,
            "reason": report.get_reason_display(),
            "target": report.content_object,
            "reports_url": _reports_url(request),
        },
        # Вид спорта у жалобы может быть пустым: тогда письмо уходит всем,
        # и это правильный исход — жалоба не должна потеряться.
        sport=report.sport,
    )


def notify_author_report(report):
    """Письмо автору цели об уточнении сведений. Возвращает число писем.

    Уточнение адресовано автору, только если есть кому его показать:
    автор активен, не анонимизирован, у него есть адрес и он не сам
    заявитель. Проверка повторяет `is_author_addressed()`: маршрутизация
    такого не пропустит, а письмо — последняя точка, где ошибка стала бы
    заметной человеку. Пустая проверка здесь страховка, а не второе правило.

    Ошибку не глотает: `send_user_email` устроен для писем человеку,
    и повтор попытки делает задача. Автор иначе не узнает об уточнении.

    Текст нейтральный: замечание к данным, а не претензия к автору.
    Срок назван явно — человек понимает, что будет, если он промолчит.
    """
    target = report.content_object
    author = target_author(target)
    if author is None or not author.is_active or author.is_anonymized:
        return 0
    if not author.email or author.pk == report.reporter_id:
        return 0
    return send_user_email(
        subject=_("Уточнение сведений: %(target)s") % {"target": target},
        template="moderation/email/report_author_notification.txt",
        context={
            "report": report,
            "reason": report.get_reason_display(),
            "target": target,
            "target_url": site_url(target.get_absolute_url()),
            "edit_url": _edit_url(target),
            "contact_email": settings.SPORTMEMO_CONTACT_EMAIL,
        },
        recipient=author.email,
    )


def notify_moderator_digest(user, digest):
    """Письмо-дайджест одному модератору. Ошибку не глотает.

    Дайджест уходит человеку, а не списку адресатов: у каждого своя область
    и своё число объектов, поэтому письма разные и тема считается по
    конкретному получателю. Сбой на одном адресате не должен мешать
    остальным — это решает команда, а не функция: она поднимает ошибку,
    чтобы вызывающий её увидел и пошёл к следующему.

    Пустой дайджест сюда не попадает: «ничего не ждёт» каждый день стало бы
    обоями, и человек перестал бы читать письма вовсе. Проверка стоит
    у вызывающего, потому что он же решает, кого обходить.
    """
    return send_user_email(
        subject=digest_subject(digest),
        template="moderation/email/digest_notification.txt",
        context={
            "digest": digest,
            "queue_url": site_url(reverse("moderation:queue")),
            "people_url": site_url(reverse("moderation:people")),
            "claims_url": site_url(reverse("moderation:claims")),
            "reports_url": _reports_url(),
        },
        recipient=user.email,
    )


def notify_reporter_decision(report):
    """Письмо заявителю о решении жалобы. Возвращает число отправленных.

    Только активный пользователь: после анонимизации (5.6) адрес
    становится `deleted-…@invalid`, а `is_active=False`, и наивный код
    отправлял бы письмо в никуда на каждое решение. Анонимной жалобе
    писать некуда — возвращаем 0. Проверка живёт здесь, а не в задаче:
    она про данные, а не про очередь.

    Ошибку не глотает: `send_user_email` устроен иначе, чем письмо
    модераторам, и повтор попытки делает задача. Письмо — единственный
    канал, которым заявитель узнаёт решение, и тихо потерять его нельзя.

    Текст нейтральный: ни «на вас пожаловались», ни имени модератора.
    Отклонение жалобы — тоже решение, и его текст объясняет причину.
    """
    reporter = report.reporter
    if reporter is None or not reporter.is_active or not reporter.email:
        return 0
    reason = report.get_reason_display()
    return send_user_email(
        subject=_("Решение по вашей жалобе: %(reason)s") % {"reason": reason},
        template="moderation/email/report_decision.txt",
        context={
            "target": report.content_object or "—",
            "resolution": report.resolution,
            "contact_email": settings.SPORTMEMO_CONTACT_EMAIL,
        },
        recipient=reporter.email,
    )


def notify_claim_decision(claim):
    """Письмо заявителю о решении по заявке «это я». Возвращает число писем.

    Без письма человек не узнает ни о подтверждении, ни о причине отказа:
    страницы «мои заявки» нет. Проверки те же, что у решения по жалобе:
    заявителя нет, аккаунт неактивен или анонимизирован, адреса нет —
    писать некуда, возвращаем 0.

    Имя в теме — `public_name`: скрытая фамилия несовершеннолетнего не
    должна попасть даже в заголовок письма. Ссылка на правку есть только
    при подтверждении: до него заявитель править карточку не может.

    Ошибку не глотает: `send_user_email` устроен для писем человеку,
    повтор делает задача.
    """
    applicant = claim.user
    if (
        applicant is None
        or not applicant.is_active
        or applicant.is_anonymized
        or not applicant.email
    ):
        return 0
    person = claim.person
    approved = claim.status == PersonClaimStatus.APPROVED
    name = person.public_name
    if approved:
        subject = _("Заявка «Это я» подтверждена: %(name)s") % {"name": name}
        edit_url = site_url(reverse("catalog:person_update", args=[person.slug]))
    else:
        subject = _("Заявка «Это я» отклонена: %(name)s") % {"name": name}
        edit_url = ""
    return send_user_email(
        subject=subject,
        template="moderation/email/claim_decision.txt",
        context={
            "claim": claim,
            "person": person,
            "approved": approved,
            "reason": claim.reason,
            "person_url": site_url(person.get_absolute_url()),
            "edit_url": edit_url,
            "contact_email": settings.SPORTMEMO_CONTACT_EMAIL,
        },
        recipient=applicant.email,
    )
