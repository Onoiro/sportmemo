"""Пайплайн обработки фотографии и правила загрузки.

Сервис знает о модели и хранилище, но вся работа с пикселями лежит
в `apps/photos/processing.py`. Здесь — порядок шагов, запись полей
и превращение ошибки в статус `failed`: иначе один битый файл уронил бы
проход бэкфилла. Наружу выходит только `StorageUnavailable` — временная
недоступность хранилища, единственный случай, который имеет смысл
повторить.

Здесь же правила загрузки: суточный лимит, право на правку метаданных
и резолв названия команды или события, введённого текстом. Они общие для
формы и представления, поэтому живут в сервисе, а не в каждом из них по
отдельности. Статус нового объекта считается не здесь, а в
`apps/moderation/services.py`: правило одно для фото, команды и события.
"""

import io
import logging
from datetime import timedelta

from django.core.exceptions import PermissionDenied
from django.core.files.base import ContentFile
from django.utils import timezone
from PIL import Image, UnidentifiedImageError

from apps.core.models import Status
from apps.photos.exif import extract_exif
from apps.photos.models import Photo, ProcessingStatus
from apps.photos.processing import (
    WORK_COPY_MAX_SIDE,
    apply_crop,
    apply_rotation,
    encode_display,
    fit_max_side,
    make_display,
    normalize_crop_data,
    normalize_orientation,
    perceptual_hash,
    scale_crop_data,
)

logger = logging.getLogger(__name__)

# Поля, которые обновляет обработка. Список нужен для `update_fields`:
# одна запись в истории вместо двух, а `updated_at` попадает в `lastmod`
# карты сайта.
PROCESSED_FIELDS = (
    "display",
    "width",
    "height",
    "phash",
    "exif",
    "processing_status",
    "processing_error",
    "updated_at",
)

# Сколько фото человек может загрузить за сутки. Ограничение защищает
# и сервер, и очередь модерации от одного разошедшегося альбома.
DAILY_UPLOAD_LIMIT = 50


class StorageUnavailable(Exception):
    """Хранилище временно недоступно (MinIO/S3).

    Единственная ошибка обработки, которую имеет смысл повторить: битый
    файл или превышение пикселей от повтора не исправятся, а недоступное
    хранилище — может быть. Наружу выходит только она: остальные ошибки
    сервис превращает в `failed`.
    """


def can_edit_photo(user, photo) -> bool:
    """Может ли пользователь править метаданные фотографии.

    Правит автор и модератор своего вида спорта. Посторонним — 404, а не 403:
    не раскрываем существование чужого черновика (то же правило, что
    `can_edit` в каталоге). Удалённое фото не правит никто, включая автора,
    поэтому объект для проверки берётся из `Photo.public`.
    """
    if user is None or not user.is_authenticated:
        return False
    return user.can_moderate(photo) or photo.uploaded_by_id == user.pk


def can_contribute_photo(user, photo) -> bool:
    """Может ли пользователь дополнить пустые сведения фотографии.

    Опубликованное фото дополняет любой вошедший: знание «это «Динамо»,
    1994 год» чаще есть у другого человека, а не у загрузившего альбом.
    Черновик — только автор и модератор, как и правка: посторонним
    представление отдаёт 404, а не 403, чтобы не раскрывать существование
    чужого черновика.

    Объект для проверки берётся из `Photo.public`: удалённое и слитое фото
    не дополняет никто. Заполненное поле вкладчик не меняет — это решает
    форма, а не право.
    """
    if user is None or not user.is_authenticated:
        return False
    if can_edit_photo(user, photo):
        return True
    return photo.is_public


def can_remove_person(user, photo) -> bool:
    """Может ли пользователь снять отметку человека с фото.

    Снятие — отдельное право, а не часть `can_edit_photo`: доверенный автор
    исправляет ошибочную отметку на опубликованном фото, но не получает
    полную правку чужих метаданных. Две способности независимы, как
    `is_trusted` и `is_moderator`.

    Автор и модератор своего вида спорта снимают как и правят. Доверенный —
    только на опубликованном фото: на чужом черновике его нет в публичной
    выдаче, и представление отдаёт 404, а не 403.
    """
    if user is None or not user.is_authenticated:
        return False
    if can_edit_photo(user, photo):
        return True
    return user.is_trusted and photo.is_public


def can_edit_photo_person(user, link) -> bool:
    """Может ли пользователь править роль и позицию отметки на фото.

    Правит тот, кто добавил отметку: он лучше знает, кто где стоит. Автор
    фото и модератор области правят как обычно, доверенный — только на
    опубликованном фото. `can_edit_photo()` не расширяем: доверенный
    получает узкое действие, а не чужую форму метаданных, как и со снятием
    отметки (`can_remove_person`).
    """
    if user is None or not user.is_authenticated:
        return False
    photo = link.photo
    if can_edit_photo(user, photo):
        return True
    if link.added_by_id == user.pk:
        return True
    return user.is_trusted and photo.is_public


def can_add_team(user, photo) -> bool:
    """Может ли пользователь добавить команду к фотографии.

    Добавление повторяет правило дополнения: на опубликованное фото команду
    ставит любой вошедший (вторая команда чаще известна другому человеку),
    на черновик — автор и модератор. Своя проверка завела бы второе правило
    рядом с `can_contribute_photo`, и две способности разошлись бы при первом
    изменении.
    """
    return can_contribute_photo(user, photo)


def can_change_teams(user, photo) -> bool:
    """Может ли пользователь снять команду или сделать её основной.

    Это узкое действие, а не полная правка метаданных, поэтому
    `can_edit_photo` не расширяется: доверенный автор исправляет ошибку
    на опубликованном фото, но чужую форму метаданных не получает. Две
    способности независимы, как `is_trusted` и `is_moderator`.

    Автор и модератор своего вида спорта меняют как и правят. Доверенный —
    только на опубликованном фото. Посторонним представление отдаёт 404,
    а не 403: существование чужого черновика не раскрывается.
    """
    if user is None or not user.is_authenticated:
        return False
    if can_edit_photo(user, photo):
        return True
    return user.is_trusted and photo.is_public


def resubmit_photo(photo, user) -> bool:
    """Вернуть отклонённое фото в очередь модерации.

    `rejected` был тупиком: причина видна, а действия нет, и человек
    загружал снимок заново. Повторная отправка переводит фото в `draft`,
    не создавая второй копии.

    След модерации очищается: объект снова ждёт решения, и старая дата
    решения врала бы в очереди. История `simple_history` хранит и
    отклонение, и повторную отправку, поэтому след не теряется. Журнал
    `ModerationAction` не пишется: это действие автора, а не решение
    модератора.

    Возвращает `False`, если отправлять нечего: фото удалено, не отклонено
    или ещё не обработано. Сломанный файл повторная проверка не исправит,
    автору нужно загрузить другой. Без права — `PermissionDenied`:
    представление отдаёт 404 раньше, а сервис страхует прямой вызов.

    Письма модераторам здесь нет: объект попадёт в ежедневный дайджест,
    а мгновенное письмо дублировало бы очередь.
    """
    if not can_edit_photo(user, photo):
        raise PermissionDenied
    if photo.deleted_at is not None:
        return False
    if photo.status != Status.REJECTED:
        return False
    if photo.processing_status != ProcessingStatus.PROCESSED:
        return False

    photo.status = Status.DRAFT
    photo.moderated_by = None
    photo.moderated_at = None
    photo.moderation_reason = ""
    photo.save(
        update_fields=[
            "status",
            "moderated_by",
            "moderated_at",
            "moderation_reason",
            "updated_at",
        ]
    )
    return True


def uploads_today(user) -> int:
    """Сколько фото автор загрузил за последние 24 часа.

    Окно скользящее, а не календарное: «в сутки» для человека означает
    «за последние сутки». Менеджер по умолчанию, а не `public`: удалённое
    модератором фото квоту не возвращает, иначе лимит обходился бы
    удалением.
    """
    since = timezone.now() - timedelta(hours=24)
    return Photo.objects.filter(uploaded_by=user, created_at__gte=since).count()


def upload_limit_reached(user) -> bool:
    """Исчерпан ли суточный лимит загрузок."""
    return uploads_today(user) >= DAILY_UPLOAD_LIMIT


def recent_source(photo) -> dict:
    """Происхождение из последнего фото того же автора или пустой словарь.

    Человек, оцифровывающий альбом на шестьдесят снимков, отвечает про
    источник один раз, а дальше подтверждает подсказку. Автор берётся
    у фото, а не у текущего пользователя: модератор правит чужое фото
    и не должен подставлять свой источник.

    Заполненное не перетирается: у фото уже есть `Source` или ответ автора —
    подсказки нет, иначе форма молча меняла бы то, что человек выбрал.
    Анонимизированный автор (`uploaded_by=None`) подсказки не даёт: чужие
    альбомы не сливаются в один.
    """
    if photo.uploaded_by_id is None:
        return {}
    if photo.source_id or photo.source_origin:
        return {}
    last = (
        Photo.objects.filter(uploaded_by_id=photo.uploaded_by_id)
        .exclude(source_origin="")
        .exclude(pk=photo.pk)
        .order_by("-created_at")
        .only("source_origin", "source_note")
        .first()
    )
    if last is None:
        return {}
    return {"source_origin": last.source_origin, "source_note": last.source_note}


def resolve_by_name(model, value, queryset, label):
    """Найти объект по названию, введённому человеком текстом.

    Названия команд не уникальны («Соколы» есть в разных городах), поэтому
    одного совпадения по `name` мало: если вхождений несколько, решает
    полная подпись объекта. Человек может ввести и полную подпись сразу —
    тогда совпадений по `name` нет вовсе, и подпись сравнивается
    с выборкой целиком. Неоднозначное название не угадывается: лучше пустое
    поле, чем фото не на той команде.
    """
    value = (value or "").strip()
    if not value:
        return None

    folded = value.casefold()
    matches = list(queryset.filter(name__iexact=value))
    if len(matches) == 1:
        return matches[0]

    # Сравнение подписей идёт в Python: `label` — свойство модели, а не поле,
    # и в базе его нет. Список команд вида спорта невелик, а резолв
    # выполняется один раз на отправку формы.
    candidates = matches or list(queryset)
    exact = [obj for obj in candidates if label(obj).casefold() == folded]
    if len(exact) == 1:
        return exact[0]
    if matches:
        logger.debug(
            "Название %r неоднозначно для %s: совпадений %s",
            value,
            model._meta.model_name,
            len(matches),
        )
    return None


def fail_photo(photo, message: str) -> Photo:
    """Записать ошибку обработки и вернуть объект.

    В `processing_error` идёт короткий текст, а не трейсбек: поле
    показывается человеку, а стек лежит в логе. Функция публичная, потому
    что задаче нужно оставить след после исчерпания ретраев: молча
    упавшая задача оставила бы фото в «Обрабатывается» навсегда.
    """
    photo.processing_status = ProcessingStatus.FAILED
    photo.processing_error = message
    photo.save(update_fields=list(PROCESSED_FIELDS))
    return photo


class _OriginalMissing(Exception):
    """Файла оригинала нет в хранилище — повтор не поможет."""


def _read_original_bytes(photo) -> bytes:
    """Прочитать файл оригинала из хранилища.

    `FileNotFoundError` — не временная ошибка: файла нет, и повтор его
    не создаст. Поэтому он превращается в обычный отказ обработки.
    Остальные `OSError` приходят от недоступного хранилища — их повторяют.
    """
    try:
        with photo.original.storage.open(photo.original.name, "rb") as handle:
            return handle.read()
    except FileNotFoundError as exc:
        logger.warning("Оригинал фото #%s не найден в хранилище", photo.pk)
        raise _OriginalMissing from exc
    except OSError as exc:
        logger.warning("Хранилище недоступно для фото #%s: %s", photo.pk, exc)
        raise StorageUnavailable(str(exc)) from exc


def _decode_original(data: bytes) -> Image.Image:
    """Полностью декодировать оригинал.

    `Image.open` ленив: битый файл падает на первом обращении к пикселям,
    а не на открытии. Поэтому `load()` вызывается здесь — иначе ошибка
    декодирования всплыла бы на ресайзе.
    """
    image = Image.open(io.BytesIO(data))
    image.load()
    return image


def process_photo(photo: Photo) -> Photo:
    """Нормализовать оригинал и заполнить производные поля.

    Повторный вызов пересчитывает `display` заново (например, после правки
    `crop_data`). Старый файл остаётся в хранилище: сборка мусора отложена
    до P3-11, а удалять файл, на который могла попасть ссылка из кэша
    мессенджера, хуже, чем оставить его лежать.

    Координаты `crop_data` приходят из браузера в полном размере кадра:
    иначе при смене `WORK_COPY_MAX_SIDE` все сохранённые кропы поехали бы.
    Работа же идёт с уменьшенной рабочей копией, поэтому координаты
    пересчитываются на неё — без масштаба кроп фото больше 2500 px
    вырезал бы не тот участок (клампинг по границам скрыл бы ошибку).

    `StorageUnavailable` не ловится: повтор — решение вызывающего, а
    команда бэкфилла пропускает такое фото и идёт дальше.
    """
    if not photo.original:
        return fail_photo(photo, "Оригинал не загружен")

    # Статус «в обработке» виден и в кабинете, и в админке. Без него фото
    # осталось бы в «Обрабатывается» и после падения воркера — не отличить
    # работающую обработку от брошенной. Пишем через `update()`: служебная
    # пометка не должна попадать в журнал истории и сдвигать `updated_at`
    # (он идёт в `lastmod` карты сайта).
    if photo.processing_status != ProcessingStatus.PROCESSING:
        photo.processing_status = ProcessingStatus.PROCESSING
        Photo.objects.filter(pk=photo.pk).update(
            processing_status=ProcessingStatus.PROCESSING
        )

    try:
        data = _read_original_bytes(photo)
        image = _decode_original(data)
        # EXIF читается до транспонирования: `exif_transpose` возвращает
        # копию без тега `Orientation`, и ориентация потерялась бы.
        exif = extract_exif(image)

        working = normalize_orientation(image)
        # Размер «как видит человек» нужен до уменьшения копии: он задаёт
        # систему координат `crop_data` и знаменатель масштаба.
        source_width = working.width
        # Рабочая копия до 2500 px: дальше вся работа идёт с ней,
        # а `display` всё равно не больше 2048 px.
        working = fit_max_side(working, WORK_COPY_MAX_SIDE)
        factor = working.width / source_width
        # Нормализация нужна сервису отдельно: в базе мог оказаться мусор
        # или запись старой версии — правило «что считается кропом» одно.
        crop_data = normalize_crop_data(photo.crop_data)
        working = apply_rotation(working, crop_data.get("rotate", 0))
        working = apply_crop(working, scale_crop_data(crop_data, factor))

        display = make_display(working)
        payload = encode_display(display)
    except _OriginalMissing:
        return fail_photo(photo, "Оригинал не найден в хранилище")
    except Image.DecompressionBombError:
        logger.exception("Фото #%s больше допустимого размера", photo.pk)
        return fail_photo(photo, "Слишком большое изображение")
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        logger.exception("Не удалось обработать фото #%s", photo.pk)
        return fail_photo(photo, f"Не удалось прочитать файл: {type(exc).__name__}")

    # Старый файл `display` не удаляем: см. docstring.
    photo.display.save("display.jpg", ContentFile(payload), save=False)
    photo.width, photo.height = display.size
    photo.phash = perceptual_hash(display)
    photo.exif = exif
    photo.processing_status = ProcessingStatus.PROCESSED
    photo.processing_error = ""
    photo.save(update_fields=list(PROCESSED_FIELDS))
    _refresh_avatar_previews(photo)
    logger.info("Фото #%s обработано: %s×%s", photo.pk, photo.width, photo.height)
    return photo


def _refresh_avatar_previews(photo):
    """Пересчитать превью людей, у кого это главное фото.

    Превью строится по `display`, а переобработка кадра меняет и картинку,
    и её размеры. Ошибка пересчёта не должна ломать обработку фото: превью
    — производная, её восстановит команда `people_avatars`.
    """
    try:
        from apps.catalog.avatars import refresh_avatars_for_photo
        from apps.catalog.models import Person

        if Person.objects.filter(avatar=photo).exists():
            refresh_avatars_for_photo(photo)
    except Exception as exc:  # превью не важнее самого фото
        logger.warning(
            "Не удалось обновить превью аватаров фото #%s: %s", photo.pk, exc
        )
