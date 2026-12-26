"""Несколько команд на фото: добавление, снятие и слияние связей.

Основная команда живёт в `Photo.team`, дополнительные — в `PhotoTeam`.
Правило «основная не входит в дополнительные» проверяется здесь, а не
в базе: сравнение идёт между колонкой `Photo.team_id` и строкой другой
таблицы, и `UniqueConstraint` его не выразит. Форма и представление
зовут эти функции, чтобы не заводить вторую копию правила.

`PhotoTeam` — не содержательная сущность: снятие физическое, как
у `PhotoPerson` (`deleted_at` у связи нет). Права проверяет
представление через `can_add_team()` и `can_change_teams()`; модуль
про пользователя знает только как про автора связи.
"""

from django.db import IntegrityError, transaction
from django.db.models import Q

from apps.catalog.models import Team
from apps.core.models import Status
from apps.photos.models import PhotoPerson, PhotoTeam
from apps.photos.services import resolve_by_name

# Одна основная команда и до трёх дополнительных. Игровые виды спорта
# дают на снимке две команды, турнир — три; больше четырёх почти не
# бывает, а предел защищает блок от мусора. Слияние дубликатов лимит
# может превысить осознанно: терять данные хуже, чем показать пятую.
MAX_PHOTO_TEAMS = 4


def photo_teams(photo) -> tuple:
    """Дополнительные связи в порядке показа: по названию команды.

    Порядок тот же, что у `Photo.teams`: основная первой, остальные
    по алфавиту. Сортировка в Python, а не `order_by`: при
    `prefetch_related` сортировка в SQL всё равно даёт второй запрос,
    а список команд на фото мал.
    """
    links = sorted(
        photo.photo_teams.select_related("team"),
        key=lambda link: link.team.name.casefold(),
    )
    return tuple(links)


def teams_limit_reached(photo) -> bool:
    """Исчерпан ли предел команд на фото.

    Считаются команды, а не связи: битые данные (основная ещё и в
    `photo_teams`) не должны занимать лишний слот.
    """
    return len(photo.teams) >= MAX_PHOTO_TEAMS


def team_queryset(photo, user):
    """Что видно при резолве названия команды.

    Опубликованные команды вида спорта, свои черновики и уже привязанные
    команды. Свой черновик нужен: команду заводят прямо перед загрузкой
    фото в неё, и модератор ещё не успел её опубликовать. Привязанная
    команда входит всегда: правку не должно блокировать название, которое
    человек не менял.
    """
    visible = Q(status=Status.PUBLISHED)
    if user is not None and user.is_authenticated:
        visible |= Q(created_by=user)
    visible |= Q(pk__in=photo.extra_teams.values("pk"))
    if photo.team_id:
        visible |= Q(pk=photo.team_id)
    return Team.objects.filter(sport=photo.sport, deleted_at__isnull=True).filter(
        visible
    )


def resolve_team(photo, user, value):
    """Найти команду по названию, введённому текстом.

    Резолв общий с формой загрузки (`resolve_by_name`): неоднозначное
    название не угадывается, иначе фото уйдёт не на ту команду.
    """
    return resolve_by_name(
        Team, value, team_queryset(photo, user), lambda team: team.full_name
    )


def add_team(photo, team, user) -> PhotoTeam | None:
    """Добавить команду в дополнительные.

    `None` значит «ничего не изменилось»: команда не передана, уже стоит
    основной, уже добавлена или предел исчерпан. Представление по `None`
    показывает сообщение, поэтому сервис не решает, что сказать человеку.

    Лимит проверяет сервис, а не представление: то же правило нужно
    слиянию и тестам, а вторая проверка рядом с первой разошлась бы.
    """
    if team is None or team.pk == photo.team_id:
        return None
    if photo.photo_teams.filter(team=team).exists():
        return None
    if teams_limit_reached(photo):
        return None
    author = user if user is not None and user.is_authenticated else None
    try:
        return PhotoTeam.objects.create(photo=photo, team=team, added_by=author)
    except IntegrityError:
        # Два одновременных клика: `UniqueConstraint(photo, team)` поймал
        # второй, и это не ошибка человека.
        return None


def remove_team(photo, link) -> bool:
    """Снять дополнительную команду.

    Основную не снимают, а меняют: без команды фото потеряло бы привязку
    к альбому. Связь ищется вместе с фото у вызывающего, здесь только
    защита от чужой связи.

    Отметки, закреплённые за снятой командой, переходят на основную
    (`team = NULL`), иначе эффективная команда осталась бы вне команд
    снимка. Сброс идёт `update()`, без записи в `simple_history`:
    это служебная нормализация, а не действие человека.
    """
    if link.photo_id != photo.pk or link.team_id == photo.team_id:
        return False
    with transaction.atomic():
        PhotoPerson.objects.filter(photo=photo, team_id=link.team_id).update(team=None)
        link.delete()
    return True


def set_primary_team(photo, team, user) -> bool:
    """Сделать дополнительную команду основной.

    Старая основная уходит в дополнительные, новая убирается из связей:
    одна команда не может быть и основной, и дополнительной. Число команд
    не растёт, поэтому лимит здесь не нарушается.

    `False` — команда уже основная или её нет среди дополнительных:
    «сделать основной» применяется к строке списка, а не к новой команде.

    Отметки нормализуются в два шага: сначала `NULL`-отметки закрепляются
    за прежней основной (она станет дополнительной), потом отметки новой
    основной становятся `NULL`. Обратный порядок отправил бы новые `NULL`
    в старую основную.
    """
    if team is None or team.pk == photo.team_id:
        return False
    link = photo.photo_teams.filter(team=team).first()
    if link is None:
        return False

    old_team = photo.team
    with transaction.atomic():
        link.delete()
        photo.team = team
        photo.save(update_fields=["team", "updated_at"])
        if old_team is not None:
            add_team(photo, old_team, user)
        if old_team is not None and old_team.pk in {t.pk for t in photo.teams}:
            PhotoPerson.objects.filter(photo=photo, team__isnull=True).update(
                team=old_team
            )
        PhotoPerson.objects.filter(photo=photo, team=team).update(team=None)
    return True


def replace_primary(photo, old_team, new_team, user) -> None:
    """Смена основной команды из полной формы.

    Фото уже сохранено с новой основной. Старая не исчезает, а уходит
    в дополнительные, если там есть место: человек исправлял привязку,
    а не стирал историю снимка. Новая команда, если была дополнительной,
    из связей убирается.

    Очистка основной при непустых дополнительных — `ValueError`:
    дополнительные без основной запрещены, и форма проверяет то же
    заранее. Исключение страхует прямой вызов, как у `reject_object`.

    Отметки нормализуются тем же порядком, что в `set_primary_team()`:
    `NULL`-отметки закрепляются за прежней основной, отметки новой
    основной становятся `NULL`.
    """
    if new_team is None:
        if photo.photo_teams.exists():
            raise ValueError("extra teams need a primary team")
        return
    if old_team is not None and old_team.pk == new_team.pk:
        return

    with transaction.atomic():
        photo.photo_teams.filter(team=new_team).delete()
        if old_team is not None:
            add_team(photo, old_team, user)
        if old_team is not None and old_team.pk in {t.pk for t in photo.teams}:
            PhotoPerson.objects.filter(photo=photo, team__isnull=True).update(
                team=old_team
            )
        PhotoPerson.objects.filter(photo=photo, team=new_team).update(team=None)


def merge_photo_teams(source, target) -> None:
    """Перенести дополнительные команды при слиянии фото.

    Связь переносится по одной, как `PhotoPerson`: массовый `update()`
    упал бы на первом дубле `(photo, team)` и потерял бы остальные.
    Дубль удаляется: канон уже знает эту команду.

    Основная команда источника при занятой основной канона уходит
    в дополнительные, а не теряется: снимок действительно был в двух
    командах. Лимит здесь не проверяется (раздел 3.7 плана).
    """
    for link in source.photo_teams.select_related("team"):
        exists = PhotoTeam.objects.filter(photo=target, team_id=link.team_id).exists()
        if exists:
            link.delete()
        else:
            link.photo = target
            link.save(update_fields=["photo", "updated_at"])

    if source.team_id and target.team_id and source.team_id != target.team_id:
        exists = PhotoTeam.objects.filter(photo=target, team_id=source.team_id).exists()
        if not exists:
            PhotoTeam.objects.create(
                photo=target,
                team=source.team,
                added_by=source.uploaded_by,
            )

    if target.team_id:
        # Основная не входит в дополнительные. Чистка нужна и после
        # переноса: связь могла прийти с фото, где эта команда была
        # дополнительной.
        PhotoTeam.objects.filter(photo=target, team_id=target.team_id).delete()


def merge_team_links(source_team, target_team) -> None:
    """Перенести связи `PhotoTeam` при слиянии команд.

    Сначала перенос с дедупликацией, потом чистка: фото, где `target`
    стала основной, не должно держать её же в дополнительных. Порядок
    важен — если чистить до переноса, связь вернётся из `source`.
    Операция идемпотентна: повторный вызов не создаёт дублей.

    Отметки людей переводятся `source → target`; там, где `target` стала
    основной командой фото, отметка нормализуется в `NULL` — эффективная
    команда остаётся среди команд снимка.
    """
    for link in PhotoTeam.objects.filter(team=source_team):
        exists = PhotoTeam.objects.filter(
            photo_id=link.photo_id, team=target_team
        ).exists()
        if exists:
            link.delete()
        else:
            link.team = target_team
            link.save(update_fields=["team", "updated_at"])

    PhotoTeam.objects.filter(team=target_team, photo__team=target_team).delete()

    PhotoPerson.objects.filter(team=source_team).update(team=target_team)
    PhotoPerson.objects.filter(team=target_team, photo__team=target_team).update(
        team=None
    )
