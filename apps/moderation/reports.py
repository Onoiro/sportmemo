"""Жалобы: правило «открыта», отбор по области и карточки списка.

Правило «жалоба открыта» живёт в `open_reports` и `is_open` рядом: список
и действие обязаны отвечать одинаково. Разойдись они — жалоба была бы видна
в списке, но не решалась бы, а это худший вид дефекта: модератор нажимает
кнопку и не понимает, почему ничего не происходит.

Свою жалобу модератор не разбирает: разбирать собственное заявление —
то же, что одобрять свой черновик. Второй человек не нужен, а решение
выглядит как проверка. Правило стоит и в выборке, и в действии: номер
жалобы угадывается по порядку, и POST обошёл бы скрытую строку списка.

Модели жалоб импортируются напрямую: это своё приложение, цикла нет.
Чужие модели (`catalog`, `photos`) тянутся через `content_type`, иначе
модуль потянул бы за собой всё приложение ради одного заголовка.

Уточнение сведений (`wrong_data`, `wrong_person`) — обращение к автору,
а не сигнал о нарушении. Правило «адресовано автору» живёт здесь двумя
копиями: `is_author_addressed()` для одного объекта и `author_addressed_q()`
для выборок. Копии обязаны совпадать: разойдись они — жалоба скрылась бы
от модератора, но не эскалировалась, или наоборот. Согласие держит тест.
"""

import logging
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta

from django.apps import apps
from django.contrib.contenttypes.models import ContentType
from django.db import transaction
from django.db.models import Exists, OuterRef, Q
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.core.authors import target_author
from apps.core.shortcuts import paginate
from apps.moderation.models import Report, ReportReason, ReportStatus

logger = logging.getLogger(__name__)

# Порция списка. Карточка жалобы легче карточки фото (превью цели
# не грузим), но 20 — уже предел для телефона.
REPORT_PAGE_SIZE = 20

# Жалоба, которую ещё можно разобрать. Решённые и отклонённые живут
# в админке: интерфейс про работу, а не про отчёт.
OPEN_STATUSES = (ReportStatus.NEW, ReportStatus.IN_REVIEW)

# Уточнение сведений — замечание к данным, а не сигнал о нарушении.
# Его решает автор: он правит знакомую форму за минуту, а модератор
# на такой жалобе только тратит время.
AUTHOR_REASONS = (ReportReason.WRONG_DATA, ReportReason.WRONG_PERSON)

# Сколько уточнение живёт у автора, прежде чем модератор увидит его сам.
# Неделя — достаточно, чтобы человек открыл почту, и не так долго,
# чтобы замечание потерялось.
ESCALATION_AGE = timedelta(days=7)

# Поле автора у целей жалоб: карточка печатает ссылку на его аккаунт,
# и цели грузятся с предвыбранным автором, чтобы число запросов не росло.
_AUTHOR_FIELDS = {
    "photo": "uploaded_by",
    "team": "created_by",
    "event": "created_by",
    "person": "created_by",
}


def is_author_addressed(report) -> bool:
    """Адресовано ли уточнение автору, а не модератору.

    Уточнение уходит автору, только если замечание исправимо правкой
    сведений и есть кому его показать: заявитель вошёл, у цели есть живой
    автор, и это не сам заявитель. Всё остальное — работа модератора,
    и такая жалоба должна попасть в очередь сразу.
    """
    if report.reason not in AUTHOR_REASONS:
        return False
    if report.reporter_id is None:
        return False
    author = target_author(report.content_object)
    if author is None:
        return False
    if not author.is_active or author.is_anonymized:
        return False
    return author.pk != report.reporter_id


def _author_addressed_reports():
    """Жалобы, которые SQL считает адресованными автору.

    Четыре `Exists` по типу цели: `Photo.uploaded_by` и `created_by`
    у команды, события и человека — разные поля, одним фильтром их
    не выразить. Модели тянутся лениво: импорт на уровне модуля дал бы цикл
    `moderation` → `catalog`/`photos`, как в `queue.py`.

    Тип цели фильтруется строками, а не `ContentType.objects.get_for_model()`:
    запрос за строкой добавился бы к каждому списку жалоб.
    """
    photo = apps.get_model("photos", "Photo")
    team = apps.get_model("catalog", "Team")
    event = apps.get_model("catalog", "Event")
    person = apps.get_model("catalog", "Person")

    def author_exists(model, field):
        """Есть ли у цели живой автор, отличный от заявителя."""
        qs = model.objects.filter(
            pk=OuterRef("object_id"),
            **{f"{field}__isnull": False},
            **{f"{field}__is_active": True},
            **{f"{field}__anonymized_at__isnull": True},
        )
        return Exists(qs.exclude(**{f"{field}_id": OuterRef("reporter_id")}))

    return Report.objects.filter(
        reporter__isnull=False,
        reason__in=AUTHOR_REASONS,
    ).filter(
        (
            Q(content_type__app_label="photos", content_type__model="photo")
            & author_exists(photo, "uploaded_by")
        )
        | (
            Q(content_type__app_label="catalog", content_type__model="team")
            & author_exists(team, "created_by")
        )
        | (
            Q(content_type__app_label="catalog", content_type__model="event")
            & author_exists(event, "created_by")
        )
        | (
            Q(content_type__app_label="catalog", content_type__model="person")
            & author_exists(person, "created_by")
        )
    )


def author_addressed_q() -> Q:
    """SQL-версия `is_author_addressed()` для выборок и эскалации.

    Одна точка правила: `open_reports()` и эскалация берут его отсюда,
    иначе жалоба была бы скрыта от модератора, но не эскалирована.
    """
    return Q(pk__in=_author_addressed_reports().values("pk"))


def open_reports(user):
    """Открытые жалобы области модератора, свежие сверху.

    Жалоба без вида спорта видна всем: `can_moderate` на объекте без вида
    спорта отвечает «можно», и фильтр списка обязан совпадать с ним.
    Иначе такая жалоба открывалась бы по прямой ссылке, но терялась
    в списке — а жалоба не должна потеряться.

    Свои жалобы исключаются через `Q(reporter__isnull=True) | ~Q(...)`:
    `exclude(reporter=user)` выбросил бы и анонимные жалобы, потому что
    сравнение с `NULL` не бывает истинным.

    Новое уточнение, адресованное автору, у модератора не показывается:
    пока автор может исправить данные сам, решение принимать некому.
    `IN_REVIEW` виден всегда — эскалация уже случилась. Уточнение без
    автора, от анонима или от самого автора не скрывается: оно сразу
    у модераторов. Стал автор неактивным — `Exists` перестаёт совпадать,
    и жалоба появляется в списке сама.
    """
    qs = Report.objects.filter(status__in=OPEN_STATUSES).select_related(
        "content_type", "reporter", "sport"
    )
    qs = qs.exclude(Q(status=ReportStatus.NEW) & author_addressed_q())

    sport_ids = user.moderated_sport_ids()
    if sport_ids is not None:
        qs = qs.filter(Q(sport__isnull=True) | Q(sport_id__in=sport_ids))

    user_id = getattr(user, "pk", None)
    if user_id is not None:
        qs = qs.filter(Q(reporter__isnull=True) | ~Q(reporter_id=user_id))

    # Свежие сверху: свежая жалоба о нарушении прав не должна ждать неделю,
    # в отличие от очереди черновиков, где старое важнее.
    return qs.order_by("-created_at", "-pk")


def escalate_overdue_reports(now=None) -> int:
    """Отдать модератору уточнения, на которые автор не ответил за неделю.

    Уточнение скрыто от модератора, пока автор может исправить данные сам.
    Но автор мог не открыть почту или забросить альбом, и замечание
    не должно потеряться: через `ESCALATION_AGE` жалоба возвращается
    в очередь сама. Неделя — срок, за который человек успевает прочитать
    письмо, и не настолько долгий, чтобы ошибка в архиве жила месяцами.

    `save()`, а не `queryset.update()`: `simple_history` пишет запись
    только на `save()`, и в истории жалобы должен остаться след перевода.
    Поэтому же `update_fields` перечисляет `updated_at`: `auto_now` сработает
    лишь для поля из списка, а дата изменения идёт в `lastmod` админки.

    Идемпотентна: второй вызов не находит `NEW` и возвращает 0.
    """
    moment = now or timezone.now()
    overdue = list(
        Report.objects.filter(
            status=ReportStatus.NEW,
            created_at__lt=moment - ESCALATION_AGE,
        ).filter(author_addressed_q())
    )
    for report in overdue:
        report.status = ReportStatus.IN_REVIEW
        report.save(update_fields=["status", "updated_at"])
    return len(overdue)


def _notify_closed_correction(report) -> None:
    """Поставить заявителю письмо о закрытии уточнения. Ошибку не поднимает.

    Правка объекта уже сохранена, и падение брокера не должно превращать
    её в 500: письмо — уведомление, а не обещание. Импорт ленивый, потому
    что `tasks` тянет `emails`, а тот импортирует этот модуль: на уровне
    файла вышел бы цикл `reports → tasks → emails → reports`.
    """
    try:
        from apps.moderation.tasks import enqueue_report_decision_email

        enqueue_report_decision_email(report)
    except Exception:  # noqa: BLE001 — брокер не должен ломать правку
        logger.exception("Письмо о закрытии уточнения #%s не поставлено", report.pk)


def resolve_author_reports(obj, user) -> int:
    """Закрыть открытые уточнения по объекту, который только что правили.

    Уточнение сведений — обращение к автору, и его решение — сама правка:
    замечание больше не висит в очереди, а в истории жалобы остаётся,
    кто и когда её закрыл. Журнал `ModerationAction` не пишется: это
    не решение модератора, а следствие изменения объекта, и запись
    «жалоба решена» от имени автора размыла бы журнал решений.

    Закрываются только открытые уточнения (`wrong_data`, `wrong_person`).
    Нарушение прав правкой сведений не решается: его по-прежнему разбирает
    модератор, поэтому `copyright` здесь не трогается.

    Текст честно говорит, кто правил: автор объекта дополнил сведения
    или исправление пришло от вкладчика либо модератора. Один и тот же
    текст на все случаи врал бы в истории жалобы.

    Заявитель узнаёт о закрытии письмом: страницы «мои жалобы» нет.
    Письмо ставит `transaction.on_commit`, а не сразу: правка может
    откатиться, и письмо о закрытии, которого не было, стало бы ложью.

    `save()`, а не `queryset.update()`: `simple_history` пишет запись
    только на `save()`, и в истории жалобы должен остаться след закрытия.
    """
    content_type = ContentType.objects.get_for_model(obj)
    reports = Report.objects.filter(
        content_type=content_type,
        object_id=obj.pk,
        status__in=OPEN_STATUSES,
        reason__in=AUTHOR_REASONS,
    )
    author = target_author(obj)
    if author is not None and getattr(user, "pk", None) == author.pk:
        resolution = str(_("Автор дополнил сведения"))
    else:
        resolution = str(_("Сведения исправлены"))

    now = timezone.now()
    user_id = getattr(user, "pk", None)
    closed = 0
    for report in reports:
        report.status = ReportStatus.RESOLVED
        report.resolution = resolution
        report.resolved_by = user
        report.resolved_at = now
        report.save(
            update_fields=[
                "status",
                "resolution",
                "resolved_by",
                "resolved_at",
                "updated_at",
            ]
        )
        closed += 1
        # Заявитель узнаёт о закрытии только из письма: страницы «мои
        # жалобы» нет. Себе письма нет — человек и так видит, что правка
        # сохранилась, а анонимной жалобе писать некуда.
        if report.reporter_id is not None and report.reporter_id != user_id:
            transaction.on_commit(
                lambda report=report: _notify_closed_correction(report)
            )
    return closed


def is_open(report) -> bool:
    """Можно ли ещё разобрать жалобу — то же правило для одного объекта."""
    return report.status in OPEN_STATUSES


def is_own_report(report, user) -> bool:
    """Подал ли жалобу этот пользователь. Свою разбирает другой человек.

    Анонимная жалоба «своей» не бывает: у `reporter` пусто, и без проверки
    на пустой `pk` модератор с заглушкой вместо пользователя не смог бы
    её открыть.
    """
    user_id = getattr(user, "pk", None)
    if user_id is None:
        return False
    return report.reporter_id == user_id


def targets_for(reports) -> dict[tuple[int, int], object]:
    """Цели жалоб пачкой: `(content_type_id, object_id) → объект`.

    Generic-FK даёт запрос на карточку, поэтому цели грузятся одним
    запросом на модель: число запросов не должно расти вместе с порцией.
    Одна точка загрузки нужна и странице, и дайджесту: две копии разошлись
    бы в выборе `objects`/`public`.

    Берём `objects`, а не `public`: удалённая цель нужна, чтобы карточка
    сказала «объект удалён», а не промолчала. Автор предвыбирается вместе
    с целью: карточка печатает ссылку на его аккаунт, и без предвыборки
    каждая цель дала бы отдельный запрос.
    """
    by_type = defaultdict(list)
    for report in reports:
        by_type[report.content_type_id].append(report.object_id)

    loaded = {}
    for ct_id, ids in by_type.items():
        # Кэш `ContentType`: запроса за строкой не будет.
        model = ContentType.objects.get_for_id(ct_id).model_class()
        if model is None:
            continue
        qs = model.objects.filter(pk__in=ids)
        author_field = _AUTHOR_FIELDS.get(model._meta.model_name)
        if author_field:
            qs = qs.select_related(author_field)
        for obj in qs:
            loaded[(ct_id, obj.pk)] = obj
    return loaded


def _title(obj) -> str:
    """Заголовок цели.

    У фото `str()` отдаёт «Фото #12», а модератору нужно название снимка.
    У команды и события заголовок уже собран в `str()` вместе с городом
    и годом.
    """
    title = getattr(obj, "title", "")
    if title:
        return title
    return str(obj)


def target_fields(target):
    """Заголовок, адрес и пометка цели.

    Ссылка строится только у живого объекта: удалённая и слитая цель
    отдала бы 404, а ссылка в карточке жалобы должна вести туда, куда
    обещает. Модель вне белого списка может не иметь адреса вовсе.
    """
    if target is None:
        return str(_("объект недоступен")), None, ""
    if getattr(target, "is_deleted", False):
        return _title(target), None, str(_("объект удалён"))
    if getattr(target, "merged_into_id", None):
        return _title(target), None, str(_("объект удалён"))

    get_url = getattr(target, "get_absolute_url", None)
    if get_url is None:
        return _title(target), None, ""
    try:
        url = get_url()
    except Exception:
        # Чужой метод адреса может упасть на неполных данных. Карточка
        # без ссылки лучше, чем страница с ошибкой.
        return _title(target), None, ""
    return _title(target), url, ""


def reporter_label(report) -> str:
    """Подпись заявителя. Анонимная жалоба так и называется.

    Публичная: дайджест печатает ту же подпись, что и карточка списка.
    """
    reporter = report.reporter
    if reporter is None:
        return str(_("анонимно"))
    return reporter.display_name or reporter.email


@dataclass(frozen=True)
class ReportCard:
    """Карточка жалобы с готовыми полями.

    Шаблон печатает значения и ничего не сравнивает — то же правило,
    что у `Photo.upload_state`, `Event.date_label` и `QueueCard`.
    """

    report_id: int
    reason_label: str
    comment: str
    status_label: str
    is_new: bool
    target_title: str
    target_url: str | None
    target_note: str
    reporter: str
    created_at: datetime
    # Ссылки на аккаунты заявителя и автора цели. Пустая строка —
    # аноним, анонимизированный аккаунт или отсутствующий автор.
    reporter_url: str = ""
    target_author: str = ""
    target_author_url: str = ""


def build_card(report, target) -> ReportCard:
    """Карточка жалобы. `target=None` — цель не нашлась."""
    from apps.moderation.users import account_url

    title, url, note = target_fields(target)
    author = target_author(target)
    if author is None:
        author_label = ""
    else:
        author_label = author.display_name or author.email
    return ReportCard(
        report_id=report.pk,
        reason_label=str(report.get_reason_display()),
        comment=report.comment,
        status_label=str(report.get_status_display()),
        is_new=report.status == ReportStatus.NEW,
        target_title=title,
        target_url=url,
        target_note=note,
        reporter=reporter_label(report),
        created_at=report.created_at,
        reporter_url=account_url(report.reporter),
        target_author=author_label,
        target_author_url=account_url(author),
    )


def reports_page(user, request):
    """Страница списка: `(page_obj, cards)` со свежих жалоб."""
    page_obj = paginate(request, open_reports(user), REPORT_PAGE_SIZE)
    targets = targets_for(page_obj.object_list)
    cards = [
        build_card(report, targets.get((report.content_type_id, report.object_id)))
        for report in page_obj.object_list
    ]
    return page_obj, cards
