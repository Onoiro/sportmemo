"""Сервис рамки портрета для карточки человека.

Рамка живёт отдельно от `Photo.crop_data`: тот кропит сам снимок
для галереи, `display` и `og:image` фото, а витрина карточки — отдельная
квадратная вырезка из `display` главного фото. Поэтому здесь только
`Person.avatar_crop` и производное `Person.avatar_preview`.
"""

import logging

from django.core.files.base import ContentFile
from django.db import transaction
from PIL import Image, UnidentifiedImageError

from apps.catalog.models import Person
from apps.photos.processing import (
    apply_avatar_crop,
    encode_avatar_preview,
    normalize_avatar_crop,
)

logger = logging.getLogger(__name__)

PREVIEW_NAME = "avatar.jpg"


def build_avatar_preview(person):
    """Пересчитать `avatar_preview` по главному фото и рамке.

    Возвращает человека при успехе и `None`, если главного фото нет,
    у него нет `display` или файл не читается: витрина тогда откатится
    на `thumbnail` фото, а карточка не должна падать из-за битого файла.
    Старое превью удаляется до записи: хранилище сохраняет новый файл
    рядом, а не поверх, и витрина показывала бы прежнюю картинку.
    """
    if not person.avatar_id:
        return None
    photo = person.avatar
    if not photo.display:
        return None
    try:
        with photo.display.storage.open(photo.display.name, "rb") as fh:
            with Image.open(fh) as image:
                image.load()
                square = apply_avatar_crop(image, person.avatar_crop)
                data = encode_avatar_preview(square)
    except (OSError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
        logger.warning(
            "Не удалось построить превью аватара человека #%s: %s", person.pk, exc
        )
        return None

    old = person.avatar_preview
    if old and old.name and old.storage.exists(old.name):
        old.storage.delete(old.name)
    person.avatar_preview.save(PREVIEW_NAME, ContentFile(data), save=False)
    return person


def save_avatar_crop(person, photo, crop_data):
    """Сохранить рамку портрета и пересчитать превью.

    Рамка относится к показанному фото: если главное фото ещё не выбрано
    явно, снимок закрепляется, иначе рамка описывала бы снимок, которого
    в витрине нет.
    """
    with transaction.atomic():
        person.avatar_crop = normalize_avatar_crop(crop_data)
        if not person.avatar_id:
            person.avatar = photo
        build_avatar_preview(person)
        person.save(
            update_fields=["avatar", "avatar_crop", "avatar_preview", "updated_at"]
        )
    return person


def reset_avatar_crop(person):
    """Сбросить рамку: превью снова строится по центру кадра."""
    person.avatar_crop = {}
    build_avatar_preview(person)
    person.save(update_fields=["avatar_crop", "avatar_preview", "updated_at"])
    return person


def set_avatar_photo(person, photo):
    """Назначить главное фото, сбросив рамку.

    Старая рамка к новому снимку не относится: координаты другого кадра
    вырезали бы случайный участок.
    """
    person.avatar = photo
    person.avatar_crop = {}
    build_avatar_preview(person)
    person.save(update_fields=["avatar", "avatar_crop", "avatar_preview", "updated_at"])
    return person


def refresh_avatars_for_photo(photo):
    """Пересчитать превью всем людям, у кого это главное фото.

    Удалённые люди тоже в выборке: их не показываем, но превью должно
    быть актуальным, если карточку восстановят. Ошибка одного человека
    не прерывает проход — иначе одно битое превью остановило бы всех.
    """
    refreshed = 0
    for person in Person.objects.filter(avatar=photo):
        try:
            build_avatar_preview(person)
            person.save(update_fields=["avatar_preview", "updated_at"])
        except Exception as exc:  # одно превью не должно рушить проход
            logger.warning(
                "Не удалось обновить превью аватара человека #%s: %s",
                person.pk,
                exc,
            )
            continue
        refreshed += 1
    return refreshed
