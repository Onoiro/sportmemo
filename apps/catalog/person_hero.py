"""Выбор главного фото для страницы человека.

Правило живёт в одном месте: страница человека, заявка «это я» и страница
рамки портрета должны показывать один и тот же снимок.
"""

from django.db.models import Count, OuterRef, Subquery

from apps.core.shortcuts import PHOTO_ORDERING


def hero_photo(person, photos):
    """Главное фото человека: аватар, одиночный снимок, первое видимое.

    Видимый `avatar` важнее fallback. Если аватар не выбран явно, берётся
    первое видимое фото, где человек отмечен один: центр группового снимка
    часто другой человек, а витрина карточки — квадрат с обрезкой по центру.
    Одиночное фото — предпочтение, а не замена рамке портрета: на групповом
    кадре человек всё равно может выбрать рамку на `/people/<slug>/avatar/`.
    """
    if person.avatar_id and person.avatar.is_public:
        return person.avatar
    from apps.photos.models import PhotoPerson

    # Число отметок считаем подзапросом: `photos` уже отфильтрован по
    # человеку, и `Count` по тому же join'у дал бы 1 для любого фото.
    people_count = (
        PhotoPerson.objects.filter(photo=OuterRef("pk"))
        .values("photo")
        .annotate(n=Count("pk"))
        .values("n")
    )
    single = (
        photos.annotate(people_count=Subquery(people_count))
        .filter(people_count=1)
        .order_by(*PHOTO_ORDERING)
        .first()
    )
    if single is not None:
        return single
    return photos.order_by(*PHOTO_ORDERING).first()
