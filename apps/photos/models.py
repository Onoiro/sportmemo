"""Модели фотографий: источник, фото, люди на фото."""

import uuid
from pathlib import Path

from django.conf import settings
from django.contrib.postgres.indexes import GinIndex
from django.contrib.postgres.search import SearchVectorField
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.utils.translation import gettext_lazy as _
from imagekit.models import ImageSpecField
from imagekit.processors import ResizeToFit
from simple_history.models import HistoricalRecords

from apps.core.models import (
    MergeableModel,
    SoftDeleteModel,
    Status,
    StatusModel,
    TimeStampedModel,
)
from apps.core.storage import originals_storage


def _upload_path(kind, filename):
    """UUID-имя файла: `photos/<kind>/YYYY/MM/<uuid><ext>`.

    Исходное имя не используется: оно бывает кириллическим, повторяется
    у разных людей и раскрывает содержимое альбома. Расширение оставляем —
    по нему хранилище отдаёт правильный `Content-Type`.

    Дата подставляется здесь, а не строкой `upload_to`: `strftime`
    Django применяет только к строковому `upload_to`, а не к функции.
    """
    suffix = Path(filename).suffix.lower()
    stamp = timezone.now().strftime("%Y/%m")
    return f"photos/{kind}/{stamp}/{uuid.uuid4().hex}{suffix}"


def photo_original_path(instance, filename):
    """Путь оригинала: байт в байт как загружен, с UUID-именем."""
    return _upload_path("original", filename)


def photo_display_path(instance, filename):
    """Путь версии для показа — единственного источника превью."""
    return _upload_path("display", filename)


def photo_processed_path(instance, filename):
    """Путь будущей обработки (автоуровни, реставрация)."""
    return _upload_path("processed", filename)


class SourceKind(models.TextChoices):
    """Откуда фото родом."""

    PAPER_PHOTO = "paper_photo", _("бумажное фото")
    NEGATIVE = "negative", _("негатив")
    SCAN = "scan", _("скан")
    DIGITAL = "digital", _("цифровое фото")
    NEWSPAPER = "newspaper", _("газета")
    MAGAZINE = "magazine", _("журнал")
    PROGRAM = "program", _("программа")
    TICKET = "ticket", _("билет")
    OTHER = "other", _("другое")


class SourceOrigin(models.TextChoices):
    """Происхождение снимка — простой ответ автора.

    Не то же, что `SourceKind`: тот описывает вид носителя в справочнике
    модератора, а здесь человек говорит, откуда у него файл. Пустая строка
    («не указано») отличается от «не знаю»: первое значит, что человек
    ещё не возвращался к фото, второе — осознанный ответ.
    """

    PERSONAL = "personal", _("из моего личного архива")
    OTHER_ARCHIVE = "other_archive", _("из архива другого человека")
    PRESS = "press", _("газета, журнал, книга")
    INTERNET = "internet", _("из интернета")
    UNKNOWN = "unknown", _("не знаю")


class Source(TimeStampedModel, SoftDeleteModel):
    """Источник: откуда фото родом.

    Отделено от `Photo`, потому что одна газетная страница = несколько фото,
    а одно фото = один источник.
    """

    kind = models.CharField(
        _("тип источника"),
        max_length=20,
        choices=SourceKind.choices,
        default=SourceKind.PAPER_PHOTO,
        db_index=True,
    )
    title = models.CharField(_("название"), max_length=300, blank=True)
    publication = models.CharField(_("издание"), max_length=200, blank=True)
    date = models.DateField(_("дата"), null=True, blank=True)
    page = models.CharField(_("страница"), max_length=50, blank=True)
    url = models.URLField(_("ссылка"), max_length=500, blank=True)
    holder = models.CharField(
        _("владелец оригинала"),
        max_length=200,
        blank=True,
        help_text=_("Например: «семейный архив Ивановых»"),
    )
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name=_("владелец записи"),
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="sources",
    )
    notes = models.TextField(_("примечания"), blank=True)

    history = HistoricalRecords()

    class Meta:
        verbose_name = _("источник")
        verbose_name_plural = _("источники")
        ordering = ["-date", "title"]

    def __str__(self):
        return self.title or self.get_kind_display()


class ProcessingStatus(models.TextChoices):
    """Стадия обработки — отдельно от статуса публикации."""

    UPLOADED = "uploaded", _("загружено")
    PROCESSING = "processing", _("в обработке")
    PROCESSED = "processed", _("обработано")
    FAILED = "failed", _("ошибка обработки")


# Подписи состояний в кабинете автора. Словарь, а не `choices` с
# `get_..._display()`: состояние вычисляется из двух полей сразу
# (статус публикации, обработка, удаление), и полем в базе оно не станет.
UPLOAD_STATE_LABELS = {
    "deleted": _("Удалено"),
    "failed": _("Ошибка обработки"),
    "processing": _("Обрабатывается"),
    "published": _("Опубликовано"),
    "hidden": _("Скрыто модератором"),
    "rejected": _("Отклонено"),
    "review": _("На проверке"),
}


class Photo(TimeStampedModel, StatusModel, SoftDeleteModel, MergeableModel):
    """Фотография.

    Оригинал никогда не перезаписывается: обработанная версия — производная
    в отдельном поле. Дубликаты не удаляются, а сливаются: поглощённое фото
    остаётся с `merged_into` и отдаёт 301 на канон, поэтому ссылки на него
    не ломаются.
    """

    sport = models.ForeignKey(
        "core.Sport",
        verbose_name=_("вид спорта"),
        on_delete=models.PROTECT,
        related_name="photos",
    )
    source = models.ForeignKey(
        Source,
        verbose_name=_("источник"),
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="photos",
    )
    source_origin = models.CharField(
        _("происхождение снимка"),
        max_length=20,
        choices=SourceOrigin.choices,
        blank=True,
        default="",
        db_index=True,
    )
    source_note = models.CharField(_("уточнение"), max_length=200, blank=True)
    event = models.ForeignKey(
        "catalog.Event",
        verbose_name=_("событие"),
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="photos",
    )
    team = models.ForeignKey(
        "catalog.Team",
        verbose_name=_("команда"),
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="photos",
    )
    # Основная команда остаётся отдельным полем, а не первой связью M2M:
    # она значит «к чьему альбому относится снимок», и на ней держатся
    # индекс `(team, year)`, `PhotoDetailsForm` и правила полноты.
    # Остальные команды нужны только для поиска и показа.
    extra_teams = models.ManyToManyField(
        "catalog.Team",
        verbose_name=_("ещё команды"),
        through="PhotoTeam",
        through_fields=("photo", "team"),
        related_name="extra_photos",
        blank=True,
    )
    year = models.SmallIntegerField(_("год"), null=True, blank=True, db_index=True)
    taken_date = models.DateField(_("дата съёмки"), null=True, blank=True)
    title = models.CharField(_("заголовок"), max_length=300, blank=True)
    caption = models.TextField(_("подпись"), blank=True)

    original = models.ImageField(
        _("оригинал"),
        upload_to=photo_original_path,
        max_length=255,
        storage=originals_storage,
    )
    processed = models.ImageField(
        _("обработанная версия"),
        upload_to=photo_processed_path,
        max_length=255,
        null=True,
        blank=True,
        storage=originals_storage,
    )
    display = models.ImageField(
        _("версия для показа"),
        upload_to=photo_display_path,
        max_length=255,
        null=True,
        blank=True,
        help_text=_(
            "Нормализованный оригинал или кроп без EXIF, JPEG до 2048 px. "
            "Единственный источник превью и публичных версий: без него "
            "фото показывается заглушкой."
        ),
    )
    original_filename = models.CharField(
        _("исходное имя файла"),
        max_length=255,
        blank=True,
        help_text=_("Как файл назывался у автора. Хранится для поиска в админке."),
    )

    width = models.PositiveIntegerField(_("ширина"), null=True, blank=True)
    height = models.PositiveIntegerField(_("высота"), null=True, blank=True)
    phash = models.CharField(
        _("перцептивный хеш"), max_length=64, blank=True, db_index=True
    )
    crop_data = models.JSONField(
        _("данные кропа"),
        default=dict,
        blank=True,
        help_text=_(
            "Инструкция обработки, а не новый оригинал: "
            '{"version": 1, "x", "y", "width", "height", "rotate"}. '
            "Пустой словарь — без кропа."
        ),
    )

    processing_status = models.CharField(
        _("статус обработки"),
        max_length=20,
        choices=ProcessingStatus.choices,
        default=ProcessingStatus.UPLOADED,
        db_index=True,
    )
    processing_error = models.TextField(_("ошибка обработки"), blank=True)

    # Уборка из личного списка автора. Отдельное поле, а не `deleted_at`:
    # `deleted_at` значит «скрыто решением модератора», на нём держатся
    # `public`, права на правку и журнал решений. Автор, ставящий тот же
    # признак, стёр бы разницу между уборкой в списке и решением модератора.
    cabinet_removed_at = models.DateTimeField(
        _("убрано из кабинета"), null=True, blank=True, db_index=True
    )
    rights_confirmed = models.BooleanField(
        _("права подтверждены"),
        default=False,
        help_text=_(
            "Исторический флаг для админки: на видимость фото не влияет. "
            "Ответственность за контент несёт автор (Правила сервиса)."
        ),
    )
    rights_confirmed_at = models.DateTimeField(
        _("дата подтверждения прав"), null=True, blank=True
    )
    # Полнотекстовый индекс по заголовку и подписи. Индексируются все фото,
    # включая черновики: публичность обеспечивает фильтр запроса
    # (`visible_photos()`), а не индекс.
    search_vector = SearchVectorField(_("поисковый индекс"), null=True, editable=False)
    exif = models.JSONField(_("EXIF"), default=dict, blank=True)
    views_count = models.PositiveIntegerField(_("просмотров"), default=0)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name=_("загрузил"),
        null=True,
        # Архив важнее аккаунта: фото остаются анонимными, а не исчезают.
        # `blank=False` намеренно — в админке автор по-прежнему обязателен.
        on_delete=models.SET_NULL,
        related_name="uploaded_photos",
    )

    # Превью генерируются лениво и кэшируются в хранилище (MinIO).
    # Источник — `display`, а не оригинал: пользователь кроит и поворачивает
    # кадр, и в галерее он должен видеть результат, а не исходный файл.
    thumbnail = ImageSpecField(
        source="display",
        processors=[ResizeToFit(width=400, height=400)],
        format="JPEG",
        options={"quality": 82},
    )
    preview = ImageSpecField(
        source="display",
        processors=[ResizeToFit(width=1280, height=1280)],
        format="JPEG",
        options={"quality": 85},
    )

    history = HistoricalRecords()

    class Meta:
        verbose_name = _("фотография")
        verbose_name_plural = _("фотографии")
        ordering = ["-year", "-created_at"]
        indexes = [
            models.Index(fields=["sport", "year"]),
            models.Index(fields=["sport", "status"]),
            models.Index(fields=["team", "year"]),
            models.Index(fields=["event"]),
            GinIndex(fields=["search_vector"], name="photo_search_vector_gin"),
            GinIndex(
                fields=["title"],
                name="photo_title_trgm",
                opclasses=["gin_trgm_ops"],
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(merged_into__isnull=True)
                | ~models.Q(pk=models.F("merged_into")),
                name="photo_merged_into_not_self",
            ),
        ]

    def __str__(self):
        return self.display_caption or f"Фото #{self.pk}"

    @property
    def display_caption(self) -> str:
        """Текст фото для публичного вывода: подпись, иначе заголовок.

        Заголовок остался историческим полем и в пользовательских формах
        больше не спрашивается: человек заполняет одну подпись. Старые
        фото, у которых текст лежит в заголовке, не должны потерять
        описание, поэтому правило одно на страницу, карточку, SEO и поиск.
        """
        caption = (self.caption or "").strip()
        if caption:
            return caption
        return (self.title or "").strip()

    @property
    def alt_text(self) -> str:
        """Подпись картинки для `alt`: текст фото или нейтральное слово."""
        return self.display_caption or str(_("Фотография"))

    @property
    def teams(self) -> tuple:
        """Основная команда и дополнительные, без дублей.

        Основная идёт первой: она значит «к чьему альбому относится
        снимок», и её человек ищет в подписи. Дополнительные сортируются
        по названию, чтобы порядок не зависел от порядка добавления.

        Основная может оказаться и в `photo_teams` (битые данные после
        ручной правки): дубликат отсекается, иначе одна команда стояла
        бы на странице дважды.
        """
        extra = []
        seen = set()
        if self.team_id:
            seen.add(self.team_id)
            primary = self.team
        else:
            primary = None
        for link in self.photo_teams.all():
            if link.team_id in seen:
                continue
            seen.add(link.team_id)
            extra.append(link.team)
        extra.sort(key=lambda team: team.name.casefold())
        if primary is None:
            return tuple(extra)
        return (primary, *extra)

    @property
    def extra_team_names(self) -> list:
        """Названия дополнительных команд: для поиска и тестов."""
        return [team.name for team in self.teams if team.pk != self.team_id]

    @property
    def teams_summary(self) -> str:
        """Подпись команд для карточки: название или «название, ещё N».

        На карточке места мало, а полный список команд там не нужен:
        основная названа, остальные сжаты в число.
        """
        teams = self.teams
        if not teams:
            return ""
        if len(teams) == 1:
            return teams[0].name
        return _("%(name)s, ещё %(count)d") % {
            "name": teams[0].name,
            "count": len(teams) - 1,
        }

    @property
    def teams_heading(self) -> str:
        """Заголовок списка команд на странице фото: «Команда» / «Команды»."""
        return str(_("Команды") if len(self.teams) > 1 else _("Команда"))

    def get_absolute_url(self):
        """Ссылка на страницу фото.

        `Photo` — не `SlugModel`: заголовок не уникален и часто пуст,
        поэтому URL строится по первичному ключу.
        """
        from django.urls import reverse

        return reverse("photos:photo_detail", kwargs={"pk": self.pk})

    @property
    def is_public(self) -> bool:
        """Фото публично, если опубликовано и не удалено.

        Права на фото проверяет автор, а не сервер (решение 2.1):
        `rights_confirmed` — исторический флаг и на видимость не влияет.
        """
        return self.status == Status.PUBLISHED and not self.is_deleted

    @property
    def is_removed_from_cabinet(self) -> bool:
        """Автор убрал фото из своего списка «Мои фото»."""
        return self.cabinet_removed_at is not None

    @property
    def is_page_available(self) -> bool:
        """Открывается ли страница фото.

        Удалённое модератором фото отдаёт 404 даже автору, поэтому ссылка
        на карточке вела бы в тупик. Слитый дубликат — исключение: он
        отдаёт 301 на канон, и ссылка работает.
        """
        if not self.is_deleted:
            return True
        canonical = self.merged_into if self.merged_into_id else None
        return bool(canonical and canonical.is_public)

    def remove_from_cabinet(self) -> bool:
        """Убрать фото из списка кабинета.

        Возвращает `False`, если фото уже убрано: это гонка двух вкладок,
        а не ошибка. `update_fields` не даёт лишней записи истории.
        """
        if self.cabinet_removed_at is not None:
            return False
        self.cabinet_removed_at = timezone.now()
        self.save(update_fields=["cabinet_removed_at", "updated_at"])
        return True

    def restore_to_cabinet(self) -> bool:
        """Вернуть фото в список кабинета.

        Возвращает `False`, если фото и так в списке: правило то же,
        что у уборки.
        """
        if self.cabinet_removed_at is None:
            return False
        self.cabinet_removed_at = None
        self.save(update_fields=["cabinet_removed_at", "updated_at"])
        return True

    @property
    def upload_state(self) -> str:
        """Состояние фото в кабинете автора — ключ плашки.

        Порядок проверок идёт от самого сильного признака: удалённое фото
        с `published` должно читаться как «Удалено», а не «Опубликовано»,
        иначе плашка врала бы о судьбе снимка. Живёт в модели по тому же
        правилу, что `Event.date_label`: шаблон печатает готовое, а не
        сравнивает статусы.
        """
        if self.is_deleted:
            return "deleted"
        if self.processing_status == ProcessingStatus.FAILED:
            return "failed"
        if self.processing_status in (
            ProcessingStatus.UPLOADED,
            ProcessingStatus.PROCESSING,
        ):
            return "processing"
        if self.status == Status.PUBLISHED:
            return "published"
        if self.status == Status.HIDDEN:
            return "hidden"
        if self.status == Status.REJECTED:
            return "rejected"
        return "review"

    @property
    def upload_state_label(self) -> str:
        """Переведённая подпись состояния для плашки кабинета."""
        return str(UPLOAD_STATE_LABELS[self.upload_state])

    def save(self, *args, **kwargs):
        if not self.year and self.taken_date:
            taken_date = (
                parse_date(self.taken_date)
                if isinstance(self.taken_date, str)
                else self.taken_date
            )
            if taken_date:
                self.year = taken_date.year
        super().save(*args, **kwargs)

    def _merge_relations(self, target):
        """Перенести связи и заполнить пустые поля канона.

        Производные поля (`display`, `phash`, размеры, `crop_data`, `exif`)
        не переносятся: они описывают свой оригинал, и подстановка чужого
        `display` под свой `original` соврала бы и в админке, и в карточке.
        Нет `display` у канона — модератор жмёт «Обработать заново».
        """
        from django.contrib.contenttypes.models import ContentType

        # Импорты внутри метода: `photos` не должен зависеть от `comments`
        # и `moderation` при загрузке приложений.
        from apps.catalog.models import Person
        from apps.comments.models import Comment
        from apps.moderation.models import Report
        from apps.photos.teams import merge_photo_teams

        # `NULL`-отметки источника значат его основную команду. Если у канона
        # основная другая, отметки закрепляются за основной источника, иначе
        # после переноса они стали бы основной канона.
        if self.team_id and target.team_id and self.team_id != target.team_id:
            PhotoPerson.objects.filter(photo=self, team__isnull=True).update(
                team_id=self.team_id
            )

        for link in self.photo_persons.select_related("person"):
            # `UniqueConstraint(photo, person)`: массовый `update()` упал бы
            # на одном дубле человека и потерял бы остальные связи.
            existing = PhotoPerson.objects.filter(
                photo=target, person_id=link.person_id
            ).first()
            if existing is not None:
                # Команда дубля не теряется, если у отметки канона она пуста:
                # ручное значение у канона важнее.
                if existing.team_id is None and link.team_id is not None:
                    existing.team_id = link.team_id
                    existing.save(update_fields=["team", "updated_at"])
                link.delete()
            else:
                link.photo = target
                link.save(update_fields=["photo", "updated_at"])

        content_type = ContentType.objects.get_for_model(Photo)
        for model in (Comment, Report):
            model.objects.filter(content_type=content_type, object_id=self.pk).update(
                object_id=target.pk
            )

        if self.views_count:
            # `update()`, а не `save()`: слияние не должно плодить записи
            # истории и сдвигать `updated_at` канона на каждый счётчик.
            Photo.objects.filter(pk=target.pk).update(
                views_count=models.F("views_count") + self.views_count
            )

        # Аватар человека переводим на канон: иначе главное фото осталось бы
        # ссылкой на снимок, которого нет в публичной выдаче. Рамка портрета
        # относится к `display` источника, поэтому сбрасывается, а превью
        # пересчитывается уже по канону.
        moved_people = Person.objects.filter(avatar_id=self.pk)
        if moved_people.exists():
            moved_people.update(avatar_id=target.pk, avatar_crop={})
            from apps.catalog.avatars import refresh_avatars_for_photo

            refresh_avatars_for_photo(target)

        filled = []
        for field in (
            "source_id",
            "source_origin",
            "source_note",
            "year",
            "team_id",
            "event_id",
            "taken_date",
        ):
            value = getattr(self, field)
            if value and not getattr(target, field):
                setattr(target, field, value)
                filled.append(field)
        if filled:
            target.save(update_fields=[*filled, "updated_at"])

        # Дополнительные команды переносим после заполнения полей: чистка
        # «основная не входит в дополнительные» должна видеть итоговую
        # основную канона, иначе связь с только что заполненной командой
        # осталась бы дублем.
        merge_photo_teams(self, target)

        # После переноса команд нормализуем отметки канона: явная команда,
        # которой у канона нет или которая стала основной, превращается
        # в `NULL`. Инвариант — эффективная команда всегда среди команд фото.
        allowed = {team.pk for team in target.teams} - {target.team_id}
        stale = PhotoPerson.objects.filter(photo=target, team__isnull=False)
        if allowed:
            stale = stale.exclude(team_id__in=allowed)
        stale.update(team_id=None)


class PhotoTeam(TimeStampedModel):
    """Дополнительная команда на фото (основная живёт в `Photo.team`).

    В игровых видах спорта на снимке почти всегда две команды, а после
    турнира — три и больше. Основная отделена от дополнительных осознанно:
    основная — та, к чьему альбому относится снимок, дополнительные — те,
    кто на нём есть.

    Through-модель, а не простой M2M: `added_by` и `added_at` нужны
    суточному лимиту вклада и блоку «Подпись дополнили», и правила вклада
    не заводят второй журнал. `PhotoTeam` — не содержательная сущность,
    поэтому снимается физически, как `PhotoPerson`: `deleted_at` у неё нет,
    а инвариант о мягком удалении касается объектов с этим полем.
    """

    photo = models.ForeignKey(
        Photo,
        verbose_name=_("фотография"),
        on_delete=models.CASCADE,
        related_name="photo_teams",
    )
    # Обратная связь не нужна: «фото, где команда дополнительная» уже
    # называется `Team.extra_photos`, и второе имя путало бы читателя.
    team = models.ForeignKey(
        "catalog.Team",
        verbose_name=_("команда"),
        on_delete=models.CASCADE,
        related_name="+",
    )
    added_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name=_("добавил"),
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    added_at = models.DateTimeField(_("дата добавления"), auto_now_add=True)

    history = HistoricalRecords()

    class Meta:
        verbose_name = _("команда на фото")
        verbose_name_plural = _("команды на фото")
        ordering = ["photo", "team"]
        constraints = [
            models.UniqueConstraint(fields=["photo", "team"], name="unique_photo_team"),
        ]
        indexes = [models.Index(fields=["team"])]

    def __str__(self):
        return f"{self.team} — {self.photo}"


class PhotoPersonRole(models.TextChoices):
    """Роль человека на фото."""

    PLAYER = "player", _("игрок")
    COACH = "coach", _("тренер")
    UMPIRE = "umpire", _("судья")
    SPECTATOR = "spectator", _("зритель")
    PHOTOGRAPHER = "photographer", _("фотограф")
    OTHER = "other", _("другое")


class PhotoPerson(TimeStampedModel):
    """Человек на фото.

    Роль важна: на фото есть не только игроки, но и тренеры, судьи, зрители,
    сам фотограф.

    Команда отметки (`team`) необязательна: пустое значение значит основную
    команду снимка (`Photo.team`). Явное значение нужно, когда на снимке
    несколько команд и человек из другой. Основная команда всегда хранится
    как `NULL`, поэтому двух способов записать одно и то же нет.
    Снятие отметки физическое, как и раньше: `deleted_at` у неё нет.
    """

    photo = models.ForeignKey(
        Photo,
        verbose_name=_("фотография"),
        on_delete=models.CASCADE,
        related_name="photo_persons",
    )
    person = models.ForeignKey(
        "catalog.Person",
        verbose_name=_("человек"),
        on_delete=models.CASCADE,
        related_name="photo_persons",
    )
    role = models.CharField(
        _("роль"),
        max_length=20,
        choices=PhotoPersonRole.choices,
        default=PhotoPersonRole.PLAYER,
    )
    position = models.CharField(
        _("позиция в кадре"),
        max_length=100,
        blank=True,
        help_text=_("Например: «слева второй»"),
    )
    note = models.TextField(_("примечание"), blank=True)
    team = models.ForeignKey(
        "catalog.Team",
        verbose_name=_("команда на фото"),
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        help_text=_(
            "Оставьте пустым для основной команды снимка. "
            "Указывайте, если человек на фото из другой команды."
        ),
    )
    added_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name=_("добавил"),
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    added_at = models.DateTimeField(_("дата добавления"), auto_now_add=True)

    history = HistoricalRecords()

    class Meta:
        verbose_name = _("человек на фото")
        verbose_name_plural = _("люди на фото")
        ordering = ["photo", "position"]
        constraints = [
            models.UniqueConstraint(
                fields=["photo", "person"], name="unique_photo_person"
            ),
        ]
        indexes = [models.Index(fields=["person"])]

    def clean(self):
        """Явная команда отметки обязана входить в команды снимка.

        Правило живёт в модели, а не только в сервисах: админка и формы
        должны отвечать одинаково. Модель не импортирует `teams.py`,
        чтобы не получить цикл приложений.
        """
        super().clean()
        if self.team_id is None or self.photo_id is None:
            return
        team_ids = {self.photo.team_id, *(t.pk for t in self.photo.teams)}
        if self.team_id not in team_ids:
            raise ValidationError({"team": _("Эта команда не указана на снимке.")})

    @property
    def effective_team_id(self):
        """Команда отметки, иначе основная команда снимка."""
        return self.team_id or self.photo.team_id

    @property
    def effective_team(self):
        """Объект эффективной команды: явная или основная снимка."""
        return self.team or self.photo.team

    def __str__(self):
        return f"{self.person} — {self.photo}"
