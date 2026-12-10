"""Формы загрузки фото: файл отдельно, данные о снимке отдельно.

Две формы вместо одной — решение P3-16. Выбранный файл не переживает
переход на другую страницу, а данные о снимке переживают. Пока обе роли
играла одна форма, ошибка в названии команды или уход на её создание
теряли снимок, и человек выбирал его заново.
"""

import io
import json
import logging
import warnings

from django import forms
from django.core.validators import MaxValueValidator
from django.db.models import Case, Q, Value, When
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from PIL import Image, UnidentifiedImageError

from apps.catalog.models import Event, Person, Team
from apps.core.forms import BootstrapFormMixin
from apps.core.models import Status
from apps.photos import completeness, contributions, people, services, teams
from apps.photos.exif import extract_exif
from apps.photos.models import Photo, PhotoPerson, PhotoPersonRole, SourceOrigin
from apps.photos.processing import (
    ALLOWED_UPLOAD_FORMATS,
    MAX_SIDE_PX,
    MAX_UPLOAD_BYTES,
    MIN_SIDE_PX,
    normalize_crop_data,
    oriented_size,
)

logger = logging.getLogger(__name__)

# Раньше бейсбола в России не было, а будущий год — заведомая опечатка.
MIN_PHOTO_YEAR = 1850


class PhotoFileForm(BootstrapFormMixin, forms.Form):
    """Первый шаг загрузки: только файл.

    Файл проверяется здесь целиком — размер, формат, стороны, пиксели,
    декодирование, суточный лимит, — и сразу сохраняется. Данные о снимке
    заполняются следующим шагом, поэтому ошибка в названии команды больше
    не отнимает выбранный файл.

    Не `ModelForm`: объект собирает представление, и статус с автором туда
    нельзя подставить через POST. Штатный `ImageField` тоже не подходит —
    он проверяет файл через `Image.verify()` и прячет причину отказа
    в общее «некорректное изображение», а человеку нужно знать, что именно
    не так.
    """

    original = forms.FileField(
        label=_("Фото"),
        widget=forms.ClearableFileInput(
            attrs={"accept": "image/jpeg,image/png,image/webp,image/heic,image/heif"}
        ),
    )
    # Кроп приходит из браузера: рамка и поворот собираются в JSON на
    # отправке формы. Поле скрытое и необязательное — без JavaScript его
    # просто нет, и фото загружается целиком.
    crop_data = forms.CharField(
        label=_("Обрезка кадра"),
        required=False,
        widget=forms.HiddenInput,
    )

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        # Размер кадра «как видит человек» заполняет `clean_original`:
        # координаты кропа приходят в этой системе, и без размера их
        # не к чему клампить.
        self._source_size = None

    def clean_original(self):
        """Проверить файл: размер, формат, стороны, пиксели, декодирование.

        Формат определяется по содержимому, а не по расширению: переименованный
        `.pdf` не должен пройти, а HEIC без расширения — пройти.
        """
        upload = self.cleaned_data["original"]
        if upload.size > MAX_UPLOAD_BYTES:
            raise forms.ValidationError(
                _("Файл больше %(limit)s МБ.")
                % {"limit": MAX_UPLOAD_BYTES // (1024 * 1024)}
            )

        # Pillow закрывает переданный ему файловый объект вместе
        # с изображением, а после проверки файл ещё нужно сохранить:
        # разбираем копию в памяти.
        buffer = io.BytesIO(upload.read())
        try:
            image = self._open_image(buffer)
            try:
                self._check_format(image)
                self._check_side(image)
                self._decode(image)
                # Размер «как видит человек» нужен разбору `crop_data`:
                # координаты браузера живут в этой системе. Считаем здесь,
                # пока файл открыт, — второе открытие стоило бы столько же,
                # сколько вся проверка.
                self._source_size = oriented_size(image)
                # EXIF читается здесь же: файл уже открыт и декодирован,
                # и второе открытие ради одного поля стоило бы столько же,
                # сколько вся проверка. В базу метаданные попадут при
                # сохранении фото, но год из них — только подсказка.
                self.cleaned_data["exif"] = extract_exif(image)
            finally:
                image.close()
        finally:
            # `Image.open` и `load()` читают файл до конца: без перемотки
            # сохранение получило бы пустой файл.
            upload.seek(0)
        return upload

    def clean(self):
        cleaned_data = super().clean()
        self._check_daily_limit()
        cleaned_data["crop_data"] = self._clean_crop_data(cleaned_data)
        return cleaned_data

    def _clean_crop_data(self, cleaned_data):
        """Разобрать скрытое поле: JSON из браузера или пустая строка.

        Битый JSON — не повод отказывать в загрузке: кроп необязателен,
        а фото человек уже выбрал. Правила «что считается кропом» живут
        в `normalize_crop_data()` — второй набор в форме разошёлся бы
        с сервисом.
        """
        raw = (cleaned_data.get("crop_data") or "").strip()
        if not raw:
            return {}
        # Файл не прошёл проверку — размер кадра неизвестен, а без него
        # координаты не к чему привязать.
        if "original" not in cleaned_data:
            return {}
        try:
            data = json.loads(raw)
        except ValueError:
            logger.warning("crop_data не разбирается как JSON, кроп пропущен")
            return {}
        return normalize_crop_data(data, size=self._source_size)

    @staticmethod
    def _open_image(buffer):
        """Открыть файл, превратив предупреждение Pillow в отказ формы.

        `Image.MAX_IMAGE_PIXELS` (60 Мпикс) даёт `DecompressionBombWarning`,
        а ошибку Pillow бросает лишь при двойном превышении. Предупреждение
        поэтому тоже должно остановить загрузку: иначе файл на 100 Мпикс
        прошёл бы проверку и упал по памяти уже в обработке.
        """
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                return Image.open(buffer)
        except (Image.DecompressionBombError, Image.DecompressionBombWarning):
            raise forms.ValidationError(_pixels_message()) from None
        except UnidentifiedImageError:
            raise forms.ValidationError(
                _(
                    "Не удалось прочитать изображение. "
                    "Подходят файлы JPEG, PNG, WebP и HEIC."
                )
            ) from None
        except OSError:
            raise forms.ValidationError(
                _("Не удалось прочитать изображение: файл повреждён.")
            ) from None

    @staticmethod
    def _check_format(image):
        image_format = (image.format or "").upper()
        if image_format not in ALLOWED_UPLOAD_FORMATS:
            raise forms.ValidationError(
                _("Поддерживаются форматы: %(formats)s.")
                % {"formats": ", ".join(ALLOWED_UPLOAD_FORMATS)}
            )

    @staticmethod
    def _check_side(image):
        width, height = image.size
        if min(width, height) < MIN_SIDE_PX:
            raise forms.ValidationError(
                _(
                    "Слишком маленькое изображение: %(width)s×%(height)s px, "
                    "меньшая сторона должна быть не меньше %(min)s px."
                )
                % {"width": width, "height": height, "min": MIN_SIDE_PX}
            )
        if max(width, height) > MAX_SIDE_PX:
            raise forms.ValidationError(
                _(
                    "Слишком большое изображение: %(width)s×%(height)s px, "
                    "большая сторона может быть до %(max)s px."
                )
                % {"width": width, "height": height, "max": MAX_SIDE_PX}
            )

    @staticmethod
    def _decode(image):
        """Прочитать пиксели целиком: у обрезанного файла заголовок цел.

        Без `load()` файл, повреждённый после заголовка, прошёл бы форму
        и упал бы в обработке уже после сохранения.
        """
        try:
            image.load()
        except (OSError, ValueError):
            raise forms.ValidationError(
                _("Файл повреждён: изображение не удалось прочитать целиком.")
            ) from None

    def _check_daily_limit(self):
        """Лимит суток на автора, а не на файл: квота принадлежит человеку."""
        if self.user is None or not self.user.is_authenticated:
            return
        if services.upload_limit_reached(self.user):
            raise forms.ValidationError(
                _(
                    "За сутки можно загрузить не больше %(limit)s фотографий. "
                    "Попробуйте позже."
                )
                % {"limit": services.DAILY_UPLOAD_LIMIT}
            )


class PhotoDetailsForm(BootstrapFormMixin, forms.ModelForm):
    """Второй шаг: что человек знает о снимке.

    Одна форма служит и вторым шагом, и правкой: два маршрута с одинаковой
    формой разошлись бы в правилах доступа. Все поля необязательные —
    черновик нельзя блокировать, человек вернётся и дополнит позже.

    `Source` — справочник модератора, автор отвечает двумя простыми
    вопросами: откуда снимок и чем это уточнить. Автоматически `Source`
    не создаётся никогда: свободный текст остаётся текстом, иначе в базе
    завелись бы сотни записей «архив Иванова».

    Команда и событие вводятся текстом: подсказку даёт нативное `<datalist>`,
    а сервер резолвит введённое в объект. Без JavaScript поле работает как
    обычный текст.
    """

    team_name = forms.CharField(
        label=_("Команда"),
        max_length=300,
        required=False,
        widget=forms.TextInput(attrs={"list": "team-options", "autocomplete": "off"}),
        help_text=_(
            "Основная команда — та, к чьему альбому относится снимок. "
            "Остальные команды добавляются ниже. "
            "Начните вводить — появятся команды из архива. "
            "Если нужной нет, создайте её по ссылке ниже."
        ),
    )
    event_name = forms.CharField(
        label=_("Событие"),
        max_length=300,
        required=False,
        widget=forms.TextInput(attrs={"list": "event-options", "autocomplete": "off"}),
        help_text=_("Начните вводить — появятся события из архива."),
    )
    source_origin = forms.ChoiceField(
        label=_("Откуда снимок"),
        choices=[("", _("не указано")), *SourceOrigin.choices],
        required=False,
        help_text=_("Откуда у вас этот снимок. Необязательно."),
    )

    # Объявленные поля идут первыми, а источник — дополнительный вопрос,
    # а не главный: порядок задан явно, чтобы он не зависел от того,
    # где объявлено поле.
    field_order = [
        "team_name",
        "event_name",
        "caption",
        "year",
        "source_origin",
        "source_note",
    ]

    class Meta:
        model = Photo
        # `team` и `event` сюда не входят: они приходят названием и ставятся
        # в объект в `save()` после резолва. `title` и `taken_date` тоже
        # не входят: у фото одно текстовое поле для человека, а точная дата
        # осталась историческим полем админки.
        fields = [
            "caption",
            "year",
            "source_origin",
            "source_note",
        ]
        labels = {
            "caption": _("Подпись"),
            "year": _("Год"),
            "source_origin": _("Откуда снимок"),
            "source_note": _("Уточнение"),
        }
        help_texts = {
            "caption": _(
                "Кто на фото, что происходит, когда и где. Можно оставить пустым."
            ),
            "year": _("Если знаете. Год из файла — только подсказка."),
            "source_note": _("Например: архив И. Иванова или Советский спорт, 1994."),
        }
        widgets = {
            "caption": forms.Textarea(attrs={"rows": 4}),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        # Названия, которые не нашлись в архиве: шаблон покажет рядом
        # с ошибкой ссылку «создать с таким названием». В текст ошибки
        # ссылку не вставить — он экранируется.
        self.unresolved = {}
        if self.instance.pk and not self.is_bound:
            # Форма правки показывает текущие привязки: пустое поле
            # заставило бы вводить название заново, а человек, стерев его
            # не нарочно, отвязал бы фото от команды.
            if self.instance.team_id:
                self.initial.setdefault("team_name", self.instance.team.full_name)
            if self.instance.event_id:
                self.initial.setdefault("event_name", str(self.instance.event))

    @property
    def team_options(self):
        """Подсказки `<datalist>` для команды.

        Список строится из той же выборки, что и `clean`: подсказка чужого
        черновика привела бы человека к ошибке «не удалось найти».
        """
        return [team.full_name for team in self._queryset(Team)]

    @property
    def event_options(self):
        """Подсказки `<datalist>` для события."""
        return [str(event) for event in self._queryset(Event)]

    def clean(self):
        cleaned_data = super().clean()
        cleaned_data["team"] = self._resolve(
            Team, "team_name", cleaned_data, lambda obj: obj.full_name
        )
        cleaned_data["event"] = self._resolve(Event, "event_name", cleaned_data, str)
        self._check_year(cleaned_data)
        self._check_primary_team(cleaned_data)
        return cleaned_data

    def save(self, commit=True):
        """Сохранить поля и привязки, введённые названием.

        `team` и `event` не входят в `Meta.fields`, поэтому в объект они
        попадают только здесь. Пустое поле отвязывает фото: форма показывает
        текущее название, и стереть его — осознанное действие.

        Смену основной команды проводит `teams.replace_primary()`: старая
        не исчезает, а уходит в дополнительные. Правило живёт в модуле
        команд, а не здесь, — его же зовёт смена основной кнопкой.
        """
        photo = super().save(commit=False)
        # Старую основную запоминаем до присваивания: после него прежняя
        # привязка уже не отличима от стёртой, а человек исправлял команду,
        # а не стирал историю снимка.
        old_team = photo.team if photo.pk else None
        photo.team = self.cleaned_data.get("team")
        photo.event = self.cleaned_data.get("event")
        if commit:
            photo.save()
            teams.replace_primary(photo, old_team, photo.team, self.user)
        return photo

    def _check_primary_team(self, cleaned_data):
        """Дополнительные команды без основной запрещены.

        Очистка поля при непустом списке — ошибка, а не молчаливое удаление
        связей: дополнительные команды человек вводил осознанно. Поле,
        которого нет в форме или на котором уже стоит ошибка резолва,
        не проверяется — там своё сообщение.
        """
        if "team_name" not in self.fields:
            return
        if "team_name" in self.errors:
            return
        if cleaned_data.get("team") is not None:
            return
        if not self.instance.pk or not self.instance.photo_teams.exists():
            return
        self.add_error(
            "team_name",
            _("Укажите основную команду: у фото есть ещё команды."),
        )

    def _resolve(self, model, field_name, cleaned_data, label):
        """Резолв названия в объект с понятной ошибкой при промахе.

        Молча потерять привязку нельзя: человек решит, что фото ушло
        в команду. Неоднозначное название просит уточнить город, а не
        угадывается — фото не на той команде хуже пустого поля.
        """
        value = cleaned_data.get(field_name)
        if not value:
            return None
        resolved = services.resolve_by_name(model, value, self._queryset(model), label)
        if resolved is None:
            message = _("Не удалось найти «%(name)s». Проверьте название.")
            self.add_error(field_name, message % {"name": value})
            # Шаблон покажет рядом ссылку «создать с таким названием»:
            # без неё человек не знает, что делать дальше.
            self.unresolved[field_name] = value
        return resolved

    def _queryset(self, model):
        """Что видно при резолве: опубликованное, своё и текущая привязка.

        Свой черновик нужен: команду заводят прямо перед загрузкой фото
        в неё, и модератор ещё не успел её опубликовать. Текущая привязка
        входит всегда: правку не должно блокировать название, которое
        человек не менял, иначе модератор не сохранил бы чужой черновик.
        """
        sport = getattr(self.instance, "sport", None)
        if sport is None:
            return model.objects.none()
        visible = Q(status=Status.PUBLISHED)
        if self.user is not None and self.user.is_authenticated:
            visible |= Q(created_by=self.user)
        current = self.instance.team_id if model is Team else self.instance.event_id
        if current:
            visible |= Q(pk=current)
        return model.objects.filter(sport=sport, deleted_at__isnull=True).filter(
            visible
        )

    def _check_year(self, cleaned_data):
        """Год в пределах истории спорта."""
        year = cleaned_data.get("year")
        if year is None:
            return
        current_year = timezone.localdate().year
        if year < MIN_PHOTO_YEAR or year > current_year:
            self.add_error(
                "year",
                _("Год должен быть между %(min)s и %(max)s.")
                % {"min": MIN_PHOTO_YEAR, "max": current_year},
            )


class PhotoContributeForm(PhotoDetailsForm):
    """Дополнение пустых сведений чужого опубликованного фото.

    Наследует `PhotoDetailsForm`, чтобы резолв команды и события, проверки
    года и подсказки `<datalist>` остались одной реализацией. Своя копия
    разошлась бы с правкой на первом же изменении.

    Показывает и принимает только пустые поля: заполненное меняет автор,
    модератор или доверенный через полную правку. `clean()` повторно
    сверяет поля с базой, потому что за время открытия страницы поле мог
    заполнить другой человек. Свой `save()` нужен потому, что родительский
    всегда пишет `team` и `event` из `cleaned_data`, а у отсутствующего
    поля там `None` — он отвязал бы команду, которую форма не показывала.
    """

    # Порядок тот же, что в `PhotoDetailsForm.field_order`: форма печатает
    # только то, что осталось после отсева заполненного.
    CONTRIBUTE_FIELDS = (
        "team_name",
        "event_name",
        "caption",
        "year",
        "source_origin",
        "source_note",
    )

    # Поля формы, которым соответствует ключ правила «что считается пустым».
    # `source_origin`/`source_note` считаются отдельно: у них своя пара
    # условий, и `completeness` про уточнение ничего не знает.
    _COMPLETENESS_KEYS = {
        "team_name": "team",
        "event_name": "event",
        "caption": "caption",
        "year": "year",
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.has_changes = False
        for name in list(self.fields):
            if self._is_field_filled(name, self.instance):
                del self.fields[name]

    @classmethod
    def has_fields_for(cls, photo) -> bool:
        """Есть ли у фото хоть одно поле, которое вкладчик может заполнить.

        Ссылка на странице фото спрашивает этот помощник, а не собственную
        копию правила: иначе она вела бы на страницу без формы.
        """
        return any(
            not cls._is_field_filled(name, photo) for name in cls.CONTRIBUTE_FIELDS
        )

    @staticmethod
    def _is_field_filled(name, photo) -> bool:
        """Заполнено ли поле формы у фото.

        `source_origin` показывается, пока пуст и нет привязанного `Source`.
        `source_note` — пока пуст и нет привязанного `Source`: уточнение
        дополняет уже выбранное происхождение, а не заменяет его.
        """
        if name == "source_origin":
            return photo.source_id is not None or bool(photo.source_origin)
        if name == "source_note":
            return photo.source_id is not None or bool(
                (photo.source_note or "").strip()
            )
        key = PhotoContributeForm._COMPLETENESS_KEYS[name]
        return completeness.is_filled(photo, key)

    def clean(self):
        cleaned_data = super().clean()
        fresh = self._fresh_photo()
        # Поле, заполненное с момента открытия страницы, убираем: человек
        # не должен перезаписать чужой вклад, даже если отправил значение.
        for name in list(self.fields):
            if self._is_field_filled(name, fresh):
                self._drop_field(name, cleaned_data)
        self._check_source(cleaned_data)
        self._check_contribution_limit()
        return cleaned_data

    def _check_contribution_limit(self):
        """Не дать обычному аккаунту править чужой архив массово.

        Проверка стоит после отсева заполненного: поля, которые форма
        всё равно не запишет, лимит не расходуют. Начатая правка при
        счётчике ниже порога сохраняется целиком — граница мягкая, и
        дробить ввод из-за одного лишнего поля нельзя.
        """
        if not self.fields:
            return
        if contributions.field_limit_reached(self.user, self.instance):
            raise forms.ValidationError(
                _(
                    "За сутки можно дополнить не больше %(limit)s полей. "
                    "Попробуйте позже."
                )
                % {"limit": contributions.DAILY_FIELD_LIMIT}
            )

    def save(self, commit=True):
        """Записать только поля, оставшиеся в форме, одной записью.

        Родительский `save()` не годится: он пишет `team` и `event` всегда,
        и отсутствующее поле отвязало бы привязку. `update_fields` даёт одну
        запись истории вместо двух и не сдвигает `updated_at` зря.
        """
        photo = self.instance
        fields = []
        for name in (
            "caption",
            "year",
            "source_origin",
            "source_note",
        ):
            if name not in self.fields:
                continue
            value = self.cleaned_data.get(name)
            if value in (None, ""):
                continue
            setattr(photo, name, value)
            fields.append(name)
        # Привязки ставятся только если поле было в форме: иначе `None`
        # из `cleaned_data` отвязал бы чужую команду или событие.
        for name, attr in (("team_name", "team"), ("event_name", "event")):
            if name not in self.fields:
                continue
            resolved = self.cleaned_data.get(attr)
            if resolved is None:
                continue
            setattr(photo, attr, resolved)
            fields.append(attr)
        if commit and fields:
            photo.save(update_fields=[*fields, "updated_at"])
        self.has_changes = bool(fields)
        return photo

    def _fresh_photo(self):
        """Перечитать фото: за время открытия страницы его могли изменить."""
        only = (
            "year",
            "team_id",
            "event_id",
            "title",
            "caption",
            "source_id",
            "source_origin",
            "source_note",
            "deleted_at",
        )
        try:
            fresh = Photo.objects.only(*only).get(pk=self.instance.pk)
        except Photo.DoesNotExist:
            raise forms.ValidationError(_("Фотография больше не доступна")) from None
        if fresh.is_deleted:
            raise forms.ValidationError(_("Фотография больше не доступна"))
        return fresh

    def _drop_field(self, name, cleaned_data):
        """Убрать поле из формы, данных и ошибок: в базу оно не попадёт."""
        del self.fields[name]
        cleaned_data.pop(name, None)
        self._errors.pop(name, None)
        self.unresolved.pop(name, None)

    def _check_source(self, cleaned_data):
        """Уточнение без происхождения потерялось бы при выводе."""
        if "source_note" not in self.fields:
            return
        if not cleaned_data.get("source_note"):
            return
        if "source_origin" in self.fields:
            origin = cleaned_data.get("source_origin")
        else:
            # Поле убрано, значит происхождение уже заполнено.
            origin = True
        if not origin:
            self.add_error("source_origin", _("Выберите, откуда снимок"))


class PhotoTeamForm(BootstrapFormMixin, forms.Form):
    """Добавить команду на фото: название с подсказкой, резолв на сервере.

    Ввод устроен как у людей и события: поле с нативным `<datalist>`,
    а сервер резолвит введённое. Без JavaScript остаётся обычный текст,
    и второй реализации ввода не появляется.

    Резолв идёт через `teams.resolve_team()`, подсказки — через
    `teams.team_queryset()`: одна выборка на оба пути, иначе подсказка
    предложила бы команду, которую резолв потом не найдёт.
    """

    team_name = forms.CharField(
        label=_("Команда"),
        max_length=300,
        widget=forms.TextInput(
            attrs={
                # Свой id: на странице рядом стоит форма данных с полем
                # `team_name`, и два одинаковых id ломали бы `label for`.
                "id": "id_team_extra_name",
                "list": "photo-team-options",
                "autocomplete": "off",
            }
        ),
        help_text=_("Начните вводить — появятся команды из архива."),
    )

    def __init__(self, *args, photo, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.photo = photo
        self.user = user
        # Ненайденное название шаблон выводит ссылкой «Создать команду»:
        # в текст ошибки ссылку не вставить, он экранируется.
        self.unresolved = ""
        self.ambiguous = []

    @property
    def suggestions(self):
        """Подсказки `<datalist>`: те же кандидаты, что найдёт резолв."""
        return [team.full_name for team in teams.team_queryset(self.photo, self.user)]

    def clean_team_name(self):
        """Резолв названия: совпадение — команда, ноль — ссылка на создание.

        Угадывать нельзя: фото не на той команде хуже пустой привязки.
        Неоднозначное название («Соколы» есть в разных городах) просит
        уточнить город, а не выбирает первую строку. Кандидатов для
        подсказки ищет форма, но решение принимает `resolve_team()`:
        второй копии правила резолва здесь нет.
        """
        value = self.cleaned_data["team_name"]
        team = teams.resolve_team(self.photo, self.user, value)
        if team is None:
            candidates = list(
                teams.team_queryset(self.photo, self.user).filter(name__iexact=value)
            )
            if len(candidates) > 1:
                self.ambiguous = candidates
                raise forms.ValidationError(
                    _("Таких команд в архиве несколько. Уточните город или название.")
                )
            self.unresolved = value
            raise forms.ValidationError(
                _("Не удалось найти «%(name)s». Проверьте название.") % {"name": value}
            )
        self.cleaned_data["team"] = team
        return value


class PhotoPersonForm(BootstrapFormMixin, forms.Form):
    """Отметить человека на фото: имя с подсказкой, роль, позиция.

    Ввод устроен как у команды и события: поле с нативным `<datalist>`,
    а сервер резолвит введённое. Без JavaScript остаётся обычный текст,
    и второй реализации ввода не появляется.

    Резолв идёт через `people.resolve_person()`, а подсказки — через
    `people.person_options()`: одна выборка на оба пути, иначе подсказка
    предложит человека, которого резолв потом не найдёт.
    """

    person_name = forms.CharField(
        label=_("Кто на фото"),
        max_length=200,
        widget=forms.TextInput(attrs={"list": "person-options", "autocomplete": "off"}),
        help_text=_("Начните вводить имя — появятся люди из архива."),
    )
    role = forms.ChoiceField(
        label=_("Роль"),
        choices=PhotoPersonRole.choices,
        initial=PhotoPersonRole.PLAYER,
    )
    position = forms.CharField(
        label=_("Позиция в кадре"),
        max_length=100,
        required=False,
        help_text=_("Например: «слева второй». Необязательно."),
    )

    def __init__(self, *args, photo, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.photo = photo
        self.user = user
        # Ненайденное имя шаблон выводит ссылкой «Завести нового»:
        # в текст ошибки ссылку не вставить, он экранируется.
        self.unresolved = ""
        self.ambiguous = []

    @property
    def suggestions(self):
        """Подсказки `<datalist>`: те же кандидаты, что найдёт резолв."""
        return people.person_options(self.photo, self.user)

    def clean_person_name(self):
        """Резолв введённого имени в человека.

        Одно совпадение — человек найден; ни одного — ссылка на создание;
        несколько — список для уточнения. Угадывать нельзя: фото не на том
        человеке хуже пустой отметки, а снять её потом легко, только если
        заметил.
        """
        value = self.cleaned_data["person_name"]
        options = people.resolve_person(self.photo, self.user, value)
        if not options:
            self.unresolved = value
            raise forms.ValidationError(_("Не нашли такого человека в архиве."))
        if len(options) > 1:
            self.ambiguous = options
            raise forms.ValidationError(_("Уточните, кто из них на фото."))
        self.cleaned_data["person"] = options[0].person
        return value


class PhotoPersonEditForm(BootstrapFormMixin, forms.ModelForm):
    """Правка отметки: роль, позиция в кадре и примечание.

    Человек на снимке не меняется: ошибку в имени исправляют снятием
    и новой отметкой, а подмена человека в существующей связи потеряла бы
    автора отметки и её историю. Роль — главное, зачем форма нужна:
    «игрок» по умолчанию неверен для тренера и судьи на том же кадре.
    """

    class Meta:
        model = PhotoPerson
        fields = ["role", "position", "note"]
        labels = {
            "role": _("Роль"),
            "position": _("Позиция в кадре"),
            "note": _("Примечание"),
        }
        help_texts = {
            "position": _("Например: «слева второй». Необязательно."),
            "note": _("Только для модераторов. Необязательно."),
        }


class PersonCreateForm(BootstrapFormMixin, forms.ModelForm):
    """Завести нового человека из правки фото.

    Отдельная страница, а не `<details>`: список похожих людей сдвигал бы
    форму данных о снимке. Вид спорта в форму не входит — человек не привязан
    к виду спорта (инвариант № 1); статус и автора ставит сервис.

    `name_visibility` показывается только тому, кому его разрешает политика:
    автор, модератор области и доверенный выбирают видимость, остальные
    заводят черновик с именем без фамилии (инвариант № 8).

    Сохранение не здесь: человека, вариант имени и отметку пишет
    `people.create_person_for_photo()` одной транзакцией. `save(commit=False)`
    отдаёт несохранённый объект, который представление передаёт сервису.
    """

    alias = forms.CharField(
        label=_("Как записано в альбоме"),
        max_length=200,
        required=False,
        help_text=_("Другое написание имени, если оно есть. Необязательно."),
    )
    role = forms.ChoiceField(
        label=_("Роль"),
        choices=PhotoPersonRole.choices,
        initial=PhotoPersonRole.PLAYER,
    )
    position = forms.CharField(
        label=_("Позиция в кадре"),
        max_length=100,
        required=False,
        help_text=_("Например: «слева второй». Необязательно."),
    )
    confirm_duplicate = forms.BooleanField(
        label=_("Я проверил(а), это другой человек"),
        required=False,
    )
    birth_year = forms.IntegerField(
        label=_("Год рождения"),
        required=False,
        min_value=1850,
        help_text=_(
            "Если человек несовершеннолетний, фамилия не публикуется. Необязательно."
        ),
    )

    class Meta:
        model = Person
        fields = [
            "last_name",
            "first_name",
            "middle_name",
            "birth_year",
            "name_visibility",
        ]
        labels = {
            "last_name": _("Фамилия"),
            "first_name": _("Имя"),
            "middle_name": _("Отчество"),
            "name_visibility": _("Видимость имени"),
        }
        help_texts = {
            "last_name": _("Фамилию несовершеннолетних не публикуем."),
            "name_visibility": _(
                "«Только имя» — для несовершеннолетних: фамилия останется "
                "в базе, но не появится на сайте."
            ),
        }
        widgets = {
            "last_name": forms.TextInput(attrs={"autocomplete": "off"}),
            "first_name": forms.TextInput(attrs={"autocomplete": "off"}),
            "middle_name": forms.TextInput(attrs={"autocomplete": "off"}),
        }

    def __init__(self, *args, photo, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.photo = photo
        self.user = user
        # Будущий год — заведомая опечатка, а верхняя граница зависит
        # от текущего года, поэтому ставится здесь, а не в объявлении поля.
        self.fields["birth_year"].validators.append(
            MaxValueValidator(timezone.now().year)
        )
        # Ответ на «какой статус и какую видимость получит человек» берётся
        # из политики, а не из формы: обычный вкладчик не выбирает фамилию,
        # и подделанный POST не должен её опубликовать (инвариант № 8).
        self.policy = people.person_creation_policy(user, photo)
        if not self.policy.can_choose_visibility:
            # Поле убирается целиком: скрытый input всё равно вернул бы
            # значение из браузера, а шаблон не должен сравнивать права.
            self.fields.pop("name_visibility", None)
            self.instance.name_visibility = self.policy.name_visibility
        self.duplicates = self.find_duplicates()

    def _current(self, field_name) -> str:
        """Значение поля до отправки: для поиска похожих при открытии."""
        if self.is_bound:
            return self.data.get(self.add_prefix(field_name), "") or ""
        return (
            self.initial.get(field_name) or getattr(self.instance, field_name, "") or ""
        )

    def find_duplicates(self, first_name=None, last_name=None):
        """Люди с теми же именем и фамилией, кроме слитых.

        То же решение, что у `TeamForm.find_duplicates()`: однофамильцев
        в бейсболе много, и жёстко блокировать нельзя. Черновики других
        авторов тоже показываем — иначе за время модерации появятся
        три записи одного человека.
        """
        first = first_name if first_name is not None else self._current("first_name")
        last = last_name if last_name is not None else self._current("last_name")
        first = first.strip()
        last = last.strip()
        if not first and not last:
            return Person.objects.none()

        queryset = Person.objects.filter(
            first_name__iexact=first,
            last_name__iexact=last,
            deleted_at__isnull=True,
            merged_into__isnull=True,
        )
        if self.instance.pk:
            queryset = queryset.exclude(pk=self.instance.pk)
        # Опубликованные — первыми: на них можно дать ссылку, а черновик
        # показываем только подписью и статусом.
        return queryset.order_by(
            Case(When(status=Status.PUBLISHED, then=Value(0)), default=Value(1)),
            "last_name",
            "first_name",
        )

    def clean(self):
        cleaned_data = super().clean()
        if not self.policy.can_choose_visibility:
            # Видимость зависит от года, а год известен только здесь.
            # Сервис повторит правило: две проверки на один инвариант
            # дешевле одной утечки фамилии.
            self.instance.name_visibility = people.person_creation_policy(
                self.user, self.photo, birth_year=cleaned_data.get("birth_year")
            ).name_visibility
        first_name = cleaned_data.get("first_name")
        last_name = cleaned_data.get("last_name")
        if not first_name and not last_name:
            return cleaned_data

        self.duplicates = self.find_duplicates(first_name, last_name)
        if self.duplicates and not cleaned_data.get("confirm_duplicate"):
            self.add_error(
                "first_name",
                _("Человек с таким именем уже есть в архиве. Проверьте список выше."),
            )
        return cleaned_data


def _pixels_message():
    """Сообщение о превышении числа пикселей.

    Лимит берётся у Pillow, а не из своей константы: проверку делает он,
    и два числа разошлись бы при смене настройки.
    """
    megapixels = (Image.MAX_IMAGE_PIXELS or 0) // 1_000_000
    return _("Изображение слишком большое: больше %(mpix)s Мпикс.") % {
        "mpix": megapixels
    }
