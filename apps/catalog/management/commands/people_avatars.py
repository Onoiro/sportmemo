"""Пересборка превью главного фото людей.

Превью аватара — производная от `display` главного фото и рамки
`avatar_crop`. Смена рамки и смена фото пересчитывают его сами, но файл
может потеряться в хранилище или устареть после переобработки `display`
(её пайплайн пересчитывает превью сам, но сбой мог остаться в логе).
Эта команда пересобирает файлы, не трогая сам архив.

Ошибка одного человека не прерывает проход: одно битое фото не должно
остановить пересборку всего каталога.
"""

from django.core.management.base import BaseCommand

from apps.catalog.avatars import build_avatar_preview
from apps.catalog.models import Person


class Command(BaseCommand):
    help = (
        "Пересобрать превью главного фото людей (по умолчанию — только отсутствующие)"
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--all",
            action="store_true",
            help="Пересобрать все превью, даже существующие",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Показать, что будет сделано, ничего не записывая",
        )
        parser.add_argument(
            "--limit",
            type=int,
            help="Обработать не больше N человек",
        )

    def _missing(self, person):
        """Нет ли файла превью в хранилище.

        Смотрится хранилище, а не `bool(preview)`: у поля может быть имя
        без файла, и `bool()` ответил бы «есть».
        """
        preview = person.avatar_preview
        return not preview.name or not preview.storage.exists(preview.name)

    def handle(self, *args, **options):
        rebuild_all = options["all"]
        dry_run = options["dry_run"]
        people = (
            Person.objects.exclude(avatar__isnull=True)
            .select_related("avatar")
            .only("pk", "avatar", "avatar_crop", "avatar_preview")
            .order_by("pk")
        )
        limit = options["limit"]
        if limit is not None:
            people = people[:limit]

        rebuilt = skipped = failed = 0
        for person in people:
            label = f"#{person.pk}"
            if not person.avatar.display:
                # Превью строится по `display`: у необработанного снимка
                # источника нет, и это не ошибка.
                skipped += 1
                self.stdout.write(f"пропущено (нет display): {label}")
                continue
            try:
                if not rebuild_all and not self._missing(person):
                    skipped += 1
                    continue
                if dry_run:
                    self.stdout.write(f"будет пересобрано: {label}")
                    rebuilt += 1
                    continue
                if build_avatar_preview(person) is None:
                    raise RuntimeError("превью не построено")
                person.save(update_fields=["avatar_preview", "updated_at"])
            except Exception as exc:  # один человек не должен рушить проход
                failed += 1
                self.stdout.write(self.style.WARNING(f"ошибка: {label} — {exc}"))
                continue
            rebuilt += 1
            self.stdout.write(f"пересобрано: {label}")

        if dry_run:
            self.stdout.write(f"К пересборке: {rebuilt}")
            return
        self.stdout.write(
            self.style.SUCCESS(
                f"Пересобрано: {rebuilt}, пропущено: {skipped}, ошибок: {failed}"
            )
        )
