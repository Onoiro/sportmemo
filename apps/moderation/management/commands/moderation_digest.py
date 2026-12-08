"""Ежедневный дайджест модераторам: одно письмо со сводкой очереди.

Мгновенные письма о новых командах, событиях и повторной отправке фото
отключены: очередь одна, и письмо на каждый объект дублировало её. Жалобы
остаются мгновенными — нарушение прав не может ждать суток.

Расписание даёт systemd-таймер (06:00 UTC, 09:00 МСК), как у бэкапа:
Celery beat в проекте нет осознанно. Команда идемпотентна по смыслу —
повторный запуск в тот же день отправит письмо ещё раз, поэтому таймер
один и `Persistent=true` догоняет только пропущенный запуск.

Пустой дайджест не отправляется. Ошибка почты на одном получателе
не мешает остальным: письмо — уведомление, а не обещание, и один сбой
не должен оставить без сводки всю команду.
"""

import logging

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.moderation.digest import digest_for, digest_recipients
from apps.moderation.emails import notify_moderator_digest

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    # `gettext`, а не ленивый: `argparse` форматирует `--help` сам
    # и падает на ленивом объекте вместо строки.
    help = _("Отправить модераторам ежедневный дайджест очереди")

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help=_("Показать получателей и счётчики, писем не отправлять"),
        )
        parser.add_argument(
            "--user",
            metavar="EMAIL",
            help=_("Собрать и отправить дайджест одному получателю"),
        )

    def handle(self, *args, **options):
        now = timezone.now()
        recipients = digest_recipients()
        email = options.get("user")
        if email:
            recipients = recipients.filter(email__iexact=email)
            if not recipients:
                raise CommandError(
                    _("Получатель с адресом %(email)s не найден") % {"email": email}
                )

        dry_run = options["dry_run"]
        sent = 0
        empty = 0
        failed = 0
        for user in recipients:
            digest = digest_for(user, now)
            if digest.is_empty:
                empty += 1
                if dry_run:
                    self.stdout.write(
                        _("%(email)s: нечего отправлять") % {"email": user.email}
                    )
                continue
            if dry_run:
                self.stdout.write(
                    _("%(email)s: %(count)d")
                    % {"email": user.email, "count": digest.total}
                )
                continue
            try:
                notify_moderator_digest(user, digest)
            except Exception:  # noqa: BLE001 — один адресат не должен ронять остальных
                logger.exception("Дайджест модератору %s не отправлен", user.email)
                self.stderr.write(
                    _("%(email)s: ошибка отправки") % {"email": user.email}
                )
                failed += 1
                continue
            sent += 1

        if dry_run:
            self.stdout.write(
                _("Проверка: получателей %(count)d, писем не отправлено")
                % {"count": recipients.count()}
            )
            return

        self.stdout.write(
            _("Отправлено: %(sent)d, пустых: %(empty)d, ошибок: %(failed)d")
            % {"sent": sent, "empty": empty, "failed": failed}
        )
        if failed:
            # Ненулевой код виден в `systemctl status`: молчаливый сбой почты
            # означал бы, что модератор не получил сводку и никто не узнал.
            raise CommandError(_("Не отправлено писем: %(count)d") % {"count": failed})
