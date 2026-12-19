"""Дайджест модератора: одно письмо в день со сводкой очереди.

Дайджест — напоминание поверх существующих страниц, а не второй список.
Отбор берётся из тех же функций, что и страницы (`pending_queryset`,
`pending_people`, `open_reports`), поэтому письмо и интерфейс не могут
разойтись: модератор не увидит в письме объект, которого нет в очереди,
и не пропустит тот, что в очереди есть.

Право решает область: `digest_for(user)` фильтрует объекты по
`user.moderated_sport_ids()`, как очередь. Своё не показывается — его
решает другой модератор, и правило то же, что на странице.

Жалобы остаются мгновенными: нарушение прав и приватность не могут ждать
сутки. В дайджесте они только напоминают о себе отдельной секцией.

Порядок строк — как в интерфейсе: очередь старыми сверху, жалобы свежими
сверху. Иначе модератор, открыв страницу после письма, искал бы строки
в другом порядке и решил, что список изменился.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

from django.apps import apps
from django.contrib.auth import get_user_model
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from apps.accounts.models import UserRole
from apps.core.emails import site_url
from apps.moderation import claims, people, queue, reports

# «Новое» — объекты за последние сутки. Окно скользящее, а не календарное:
# «за сутки» для человека значит «за последние сутки», и письмо в 09:00
# не должно считать вчерашний вечер «старым».
NEW_WINDOW = timedelta(hours=24)

# Сколько строк показывать в секции. Дальше — «и ещё N»: письмо читают
# с телефона, и двадцать строк в нём уже не читаются, а очередь всё равно
# одна. Обрезка не теряет объекты: они остаются на странице.
DIGEST_ITEM_LIMIT = 10


@dataclass(frozen=True)
class DigestLine:
    """Строка дайджеста с готовыми подписями.

    Шаблон печатает значения и ничего не считает — то же правило, что
    у `QueueCard`, `PersonCard` и `ReportCard`.
    """

    kind: str
    kind_label: str
    title: str
    url: str
    author: str
    author_label: str
    created_at: datetime
    age: str


@dataclass(frozen=True)
class DigestSection:
    """Секция письма: строки и полное число объектов.

    `total` — сколько объектов ждёт на самом деле, а не сколько попало
    в письмо: по нему считается тема и подпись «и ещё N».
    """

    key: str
    title: str
    lines: tuple[DigestLine, ...]
    total: int

    @property
    def remaining(self) -> int:
        """Сколько строк не поместилось в письмо."""
        return max(self.total - len(self.lines), 0)


@dataclass(frozen=True)
class Digest:
    """Дайджест одного модератора."""

    new: DigestSection
    overdue: DigestSection
    claims: DigestSection
    reports: DigestSection

    @property
    def sections(self) -> tuple[DigestSection, ...]:
        """Секции в порядке письма."""
        return (self.new, self.overdue, self.claims, self.reports)

    @property
    def total(self) -> int:
        """Сколько всего объектов ждёт решения."""
        return sum(section.total for section in self.sections)

    @property
    def is_empty(self) -> bool:
        """Нечего показать — письма нет.

        «Ничего не ждёт» каждый день стало бы обоями, и человек перестал бы
        читать письма вовсе.
        """
        return self.total == 0


def digest_recipients():
    """Кому уходит дайджест: активные модераторы, админы и суперадмины.

    Адрес берётся из базы, а не из настройки: список модераторов меняется.
    Анонимизированный аккаунт пропускается: после 5.6 его адрес —
    `deleted-…@invalid`, и письмо ушло бы в никуда.

    Фильтр области здесь не применяется: модератор без области получит
    пустой дайджест, и письма ему не будет вовсе. Список адресатов —
    про «кто вообще может решать», а не про «что именно он видит».
    """
    User = get_user_model()
    return (
        User.objects.filter(is_active=True, anonymized_at__isnull=True)
        .exclude(email="")
        .filter(Q(role__in=[UserRole.MODERATOR, UserRole.ADMIN]) | Q(is_superuser=True))
        .order_by("pk")
        .distinct()
    )


def age_label(created_at, now) -> str:
    """Возраст строки готовой подписью: «5 ч» или «3 дн».

    Считает сервер, а не шаблон: время письма и время чтения расходятся,
    и «2 дня» в письме, прочитанном утром следующего дня, — это не ложь,
    а момент отправки.
    """
    delta = now - created_at
    hours = max(int(delta.total_seconds() // 3600), 0)
    if hours < 24:
        return _("%(hours)d ч") % {"hours": hours}
    return _("%(days)d дн") % {"days": max(delta.days, 1)}


def digest_for(user, now=None) -> Digest:
    """Дайджест одного модератора.

    Собирается всегда, даже пустой: вызывающий сам решает, отправлять ли
    письмо. Так `--dry-run` показывает «0» у модератора с пустой областью,
    а не молчит о нём.

    `now` передаётся тестами, чтобы окно «за сутки» не зависело от часов.
    """
    moment = now or timezone.now()
    entries = _entries(user)

    fresh = [entry for entry in entries if entry[0] >= moment - NEW_WINDOW]
    stale = [entry for entry in entries if entry[0] < moment - NEW_WINDOW]

    return Digest(
        new=_object_section("new", _("Новое за сутки"), fresh, moment),
        overdue=_object_section("overdue", _("Ждут дольше суток"), stale, moment),
        claims=_claim_section(user, moment),
        reports=_report_section(user, moment),
    )


def _entries(user):
    """Индекс всех объектов, ждущих решения: `(created_at, kind, pk)`.

    Один список на команды, события, фото и людей: секции различаются
    только датой создания, и собирать их двумя проходами значило бы
    дважды повторить фильтр области.

    Люди идут с ключом `person`: у них нет вида спорта и нет записи
    в реестре `QUEUE_MODELS`, но модератору они нужны в том же письме.
    """
    sport_ids = user.moderated_sport_ids()
    entries = []
    for spec in queue.QUEUE_MODELS.values():
        qs = queue.pending_queryset(spec, sport_ids=sport_ids, exclude_author=user)
        for pk, created_at in qs.values_list("pk", "created_at"):
            entries.append((created_at, spec.key, pk))
    for pk, created_at in people.pending_people(user).values_list("pk", "created_at"):
        entries.append((created_at, "person", pk))
    entries.sort()
    return entries


def _object_section(key, title, entries, now) -> DigestSection:
    """Секция из индекса: первые строки и полное число."""
    shown = entries[:DIGEST_ITEM_LIMIT]
    loaded = _load_entries(shown)
    lines = []
    for created_at, kind, pk in shown:
        obj = loaded.get((kind, pk))
        if obj is None:
            # Объект удалили между выборкой и загрузкой: строка без ссылки
            # хуже, чем её отсутствие. Число в секции остаётся прежним.
            continue
        lines.append(_line(kind, obj, created_at, now))
    return DigestSection(
        key=key,
        title=str(title),
        lines=tuple(lines),
        total=len(entries),
    )


def _load_entries(entries):
    """Объекты пачкой: `{(kind, pk): объект}`.

    Очередь грузится через `queue.load_objects()`, люди — своим запросом:
    у них другая модель и другой набор полей. Два запроса на секцию
    дешевле запроса на строку.
    """
    loaded = queue.load_objects(
        [(kind, pk) for _created_at, kind, pk in entries if kind != "person"]
    )
    person_ids = [pk for _created_at, kind, pk in entries if kind == "person"]
    if person_ids:
        model = apps.get_model("catalog.Person")
        for person in model.objects.filter(pk__in=person_ids).select_related(
            "created_by"
        ):
            loaded[("person", person.pk)] = person
    return loaded


def _line(kind, obj, created_at, now) -> DigestLine:
    """Строка объекта очереди: тип, заголовок, автор, возраст и адрес."""
    if kind == "person":
        kind_label = _("Человек")
        title = obj.public_name
        author = people.author_for(obj)
    else:
        spec = queue.QUEUE_MODELS[kind]
        kind_label = spec.label
        title = queue.title_for(obj, spec)
        author = queue.author_for(obj, spec)
    return DigestLine(
        kind=kind,
        kind_label=str(kind_label),
        title=title,
        # Абсолютный адрес: письмо читают в почтовом клиенте, и фоновая
        # задача запроса не имеет — домен берётся из sites.
        url=site_url(obj.get_absolute_url()),
        author=author,
        author_label=str(_("автор")),
        created_at=created_at,
        age=age_label(created_at, now),
    )


def _claim_section(user, now) -> DigestSection:
    """Открытые заявки «это я» без своих, старые сверху.

    Выборка та же, что у страницы `/moderation/claims/`: письмо и очередь
    не должны расходиться. Ссылка ведёт на список заявок, а не на
    карточку человека: решение принимается в очереди, и модератору нужен
    контекст остальных заявок, а не одна страница.
    """
    qs = claims.pending_claims(user)
    total = qs.count()
    shown = list(qs[:DIGEST_ITEM_LIMIT])
    url = site_url(reverse("moderation:claims"))
    lines = [
        DigestLine(
            kind="claim",
            kind_label=str(_("Заявка «это я»")),
            title=claim.person.public_name,
            url=url,
            author=claims.claim_applicant_label(claim),
            author_label=str(_("заявитель")),
            created_at=claim.created_at,
            age=age_label(claim.created_at, now),
        )
        for claim in shown
    ]
    return DigestSection(
        key="claims",
        title=str(_("Заявки «это я»")),
        lines=tuple(lines),
        total=total,
    )


def _report_section(user, now) -> DigestSection:
    """Открытые жалобы области модератора, свежие сверху.

    Жалоба не делится на «новые» и «старые»: она ждёт решения независимо
    от возраста, а нарушение прав не становится менее важным через сутки.
    """
    qs = reports.open_reports(user)
    total = qs.count()
    shown = list(qs[:DIGEST_ITEM_LIMIT])
    targets = reports.targets_for(shown)
    fallback_url = site_url(reverse("moderation:reports"))

    lines = []
    for report in shown:
        target = targets.get((report.content_type_id, report.object_id))
        title, url, _note = reports.target_fields(target)
        lines.append(
            DigestLine(
                kind="report",
                kind_label=str(report.get_reason_display()),
                title=title,
                # У удалённой цели ссылки нет: открывать нечего, а разбирают
                # жалобу всё равно на странице списка.
                url=site_url(url) if url else fallback_url,
                author=reports.reporter_label(report),
                author_label=str(_("заявитель")),
                created_at=report.created_at,
                age=age_label(report.created_at, now),
            )
        )
    return DigestSection(
        key="reports",
        title=str(_("Открытые жалобы")),
        lines=tuple(lines),
        total=total,
    )


def digest_subject(digest) -> str:
    """Тема письма по числу объектов у конкретного получателя."""
    return ngettext(
        "SportMemo: %(count)d объект ждёт проверки",
        "SportMemo: %(count)d объектов ждут проверки",
        digest.total,
    ) % {"count": digest.total}
