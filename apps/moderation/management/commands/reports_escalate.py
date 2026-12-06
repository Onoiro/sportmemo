"""Эскалация уточнений, на которые автор не ответил за неделю.

Ленивая эскалация срабатывает при открытии `/moderation/reports/`. Если
страницу никто не открывает, уточнение осталось бы у автора навсегда,
поэтому команда ставится в cron или systemd-таймер: Celery beat в проекте
нет, а вторая инфраструктура ради одного расписания не нужна.
"""

from django.core.management.base import BaseCommand
from django.utils.translation import gettext as _

from apps.moderation.reports import escalate_overdue_reports


class Command(BaseCommand):
    # `gettext`, а не ленивый: `argparse` форматирует `--help` сам
    # и падает на ленивом объекте вместо строки.
    help = _("Перевести просроченные уточнения к модераторам")

    def handle(self, *args, **options):
        count = escalate_overdue_reports()
        self.stdout.write(
            _("Уточнений передано модераторам: %(count)d") % {"count": count}
        )
