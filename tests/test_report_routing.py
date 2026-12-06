"""Тесты правила «уточнение адресовано автору».

Правило существует в двух видах: Python-проверка одного объекта и SQL-выборка
для списка. Разойдись они — жалоба скрылась бы от модератора, но никогда
не эскалировалась, или наоборот. Поэтому согласие копий проверяется отдельно,
на наборе жалоб всех трёх типов цели.
"""

import io

import pytest
from django.contrib.contenttypes.models import ContentType
from django.core.management import call_command
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from apps.moderation.models import (
    ModerationAction,
    Report,
    ReportReason,
    ReportStatus,
)
from apps.moderation.reports import (
    author_addressed_q,
    escalate_overdue_reports,
    is_author_addressed,
    resolve_author_reports,
    target_author,
)
from tests.factories import (
    EventFactory,
    ModeratorFactory,
    PhotoFactory,
    TeamFactory,
    UserFactory,
)

pytestmark = pytest.mark.django_db


def report_for(obj, reporter=None, reason=ReportReason.WRONG_DATA):
    """Жалоба на объект: тип цели и вид спорта берутся из самого объекта."""
    return Report.objects.create(
        content_type=ContentType.objects.get_for_model(obj),
        object_id=obj.pk,
        sport=getattr(obj, "sport", None),
        reporter=reporter,
        reason=reason,
    )


def age_report(report, days=8):
    """Состарить жалобу: `created_at` ставится только при создании."""
    Report.objects.filter(pk=report.pk).update(
        created_at=timezone.now() - timezone.timedelta(days=days)
    )
    report.refresh_from_db()
    return report


def addressed_correction(reporter=None):
    """Уточнение на фото живого автора — обычный кандидат на эскалацию."""
    return report_for(
        PhotoFactory(uploaded_by=UserFactory()),
        reporter=reporter or UserFactory(),
    )


@pytest.fixture(params=["photo", "team", "event"])
def target_with_author(request):
    """Цель каждого из трёх типов и её автор."""
    author = UserFactory()
    if request.param == "photo":
        return PhotoFactory(uploaded_by=author), author
    if request.param == "team":
        return TeamFactory(created_by=author), author
    return EventFactory(created_by=author), author


def test_correction_goes_to_author(target_with_author):
    """Фото, команда и событие: автор есть, заявитель другой — True."""
    obj, author = target_with_author
    report = report_for(obj, reporter=UserFactory())

    assert is_author_addressed(report) is True
    assert target_author(obj) == author


def test_reporter_is_author(target_with_author):
    """Свой снимок человек не уточняет: это правка, а не обращение."""
    obj, author = target_with_author

    assert is_author_addressed(report_for(obj, reporter=author)) is False


@pytest.mark.parametrize("kind", ["photo", "team", "event"])
def test_no_author(kind):
    """Без автора уточнение некуда отправить — его берёт модератор."""
    if kind == "photo":
        obj = PhotoFactory(uploaded_by=None)
    elif kind == "team":
        obj = TeamFactory(created_by=None)
    else:
        obj = EventFactory(created_by=None)

    assert is_author_addressed(report_for(obj, reporter=UserFactory())) is False


def test_author_is_inactive():
    """Неактивному аккаунту письмо не поможет: жалоба идёт модератору."""
    author = UserFactory(is_active=False)
    obj = PhotoFactory(uploaded_by=author)

    assert is_author_addressed(report_for(obj, reporter=UserFactory())) is False


def test_author_is_anonymized():
    """Анонимизированный автор сведений не исправит."""
    author = UserFactory(anonymized_at=timezone.now())
    obj = PhotoFactory(uploaded_by=author)

    assert is_author_addressed(report_for(obj, reporter=UserFactory())) is False


def test_anonymous_reporter():
    """Анонимное уточнение уходит модераторам: ответить некуда."""
    obj = PhotoFactory()

    assert is_author_addressed(report_for(obj, reporter=None)) is False


def test_copyright_goes_to_moderators():
    """Нарушение прав — решение модератора, а не правка автора."""
    obj = PhotoFactory()
    report = report_for(obj, reporter=UserFactory(), reason=ReportReason.COPYRIGHT)

    assert is_author_addressed(report) is False


def test_wrong_person_is_a_correction():
    """«Неверно указан человек» — тоже уточнение сведений."""
    obj = PhotoFactory()
    report = report_for(obj, reporter=UserFactory(), reason=ReportReason.WRONG_PERSON)

    assert is_author_addressed(report) is True


def test_target_author_of_nothing():
    """Цель не нашлась — автора нет, а не падение."""
    assert target_author(None) is None


def test_sql_rule_matches_python_rule():
    """SQL-выборка совпадает с Python-правилом на всех исходах."""
    reporter = UserFactory()
    author = UserFactory()
    inactive = UserFactory(is_active=False)
    anonymized = UserFactory(anonymized_at=timezone.now())

    reports = [
        report_for(PhotoFactory(uploaded_by=author), reporter=reporter),
        report_for(TeamFactory(created_by=author), reporter=reporter),
        report_for(EventFactory(created_by=author), reporter=reporter),
        report_for(PhotoFactory(uploaded_by=reporter), reporter=reporter),
        report_for(PhotoFactory(uploaded_by=None), reporter=reporter),
        report_for(PhotoFactory(uploaded_by=inactive), reporter=reporter),
        report_for(PhotoFactory(uploaded_by=anonymized), reporter=reporter),
        report_for(PhotoFactory(uploaded_by=author), reporter=None),
        report_for(
            PhotoFactory(uploaded_by=author),
            reporter=reporter,
            reason=ReportReason.COPYRIGHT,
        ),
        report_for(
            PhotoFactory(uploaded_by=author),
            reporter=reporter,
            reason=ReportReason.WRONG_PERSON,
        ),
    ]

    python_ids = {report.pk for report in reports if is_author_addressed(report)}
    sql_ids = set(
        Report.objects.filter(author_addressed_q()).values_list("pk", flat=True)
    )

    assert sql_ids == python_ids


def test_hidden_corrections_do_not_add_queries(client, moderator):
    """Исключение уточнений — подзапрос, а не запрос на жалобу.

    Тип цели фильтруется строками, поэтому `ContentType` не грузится
    на каждую строку списка. Пять скрытых уточнений стоят столько же,
    сколько одно.
    """
    client.force_login(moderator)

    def add_correction():
        return report_for(
            PhotoFactory(uploaded_by=UserFactory()), reporter=UserFactory()
        )

    add_correction()
    with CaptureQueriesContext(connection) as one:
        client.get(reverse("moderation:reports"))

    for _ in range(4):
        add_correction()

    with CaptureQueriesContext(connection) as five:
        client.get(reverse("moderation:reports"))

    assert len(five) == len(one)


class TestEscalation:
    """Уточнение возвращается модератору через неделю молчания автора.

    Скрытие работает только пока у автора есть шанс ответить. Автор мог
    не открыть почту, поэтому просроченное уточнение обязано вернуться
    в очередь само — иначе ошибка в архиве жила бы вечно.
    """

    def test_correction_older_than_a_week_goes_to_moderators(self):
        report = age_report(addressed_correction())

        assert escalate_overdue_reports() == 1

        report.refresh_from_db()
        assert report.status == ReportStatus.IN_REVIEW

    def test_young_correction_stays_with_author(self):
        report = addressed_correction()

        assert escalate_overdue_reports() == 0

        report.refresh_from_db()
        assert report.status == ReportStatus.NEW

    def test_other_reports_are_not_touched(self):
        """Нарушение и анонимное уточнение модератор видит сразу."""
        copyright_report = age_report(
            report_for(
                PhotoFactory(uploaded_by=UserFactory()),
                reporter=UserFactory(),
                reason=ReportReason.COPYRIGHT,
            )
        )
        anonymous = age_report(
            report_for(PhotoFactory(uploaded_by=UserFactory()), reporter=None)
        )

        assert escalate_overdue_reports() == 0

        copyright_report.refresh_from_db()
        anonymous.refresh_from_db()
        assert copyright_report.status == ReportStatus.NEW
        assert anonymous.status == ReportStatus.NEW

    def test_second_run_finds_nothing(self):
        """Эскалация идемпотентна: повтор ничего не делает."""
        age_report(addressed_correction())

        assert escalate_overdue_reports() == 1
        assert escalate_overdue_reports() == 0

    def test_history_records_escalation(self):
        report = age_report(addressed_correction())
        before = report.history.count()

        escalate_overdue_reports()

        assert report.history.count() == before + 1

    def test_reports_page_escalates_and_shows_report(self, client, moderator):
        """Модератор открыл список — просроченное уточнение уже в нём."""
        report = age_report(addressed_correction())
        client.force_login(moderator)

        response = client.get(reverse("moderation:reports"))

        assert response.status_code == 200
        assert report.pk in [card.report_id for card in response.context["cards"]]
        report.refresh_from_db()
        assert report.status == ReportStatus.IN_REVIEW

    def test_command_prints_count(self):
        age_report(addressed_correction())
        out = io.StringIO()

        call_command("reports_escalate", stdout=out)

        assert "1" in out.getvalue()


class TestResolveOnEdit:
    """Правка объекта закрывает открытое уточнение к его сведениям.

    Замечание к данным решается самим исправлением: держать жалобу
    в очереди после того, как поле поправлено, значит заставлять модератора
    проверять работу, которую он не делал.
    """

    def test_author_edit_closes_correction(self):
        author = UserFactory()
        photo = PhotoFactory(uploaded_by=author)
        report = report_for(photo, reporter=UserFactory())

        assert resolve_author_reports(photo, author) == 1

        report.refresh_from_db()
        assert report.status == ReportStatus.RESOLVED
        assert report.resolution == "Автор дополнил сведения"
        assert report.resolved_by == author
        assert report.resolved_at is not None

    def test_contributor_closes_correction(self):
        """Вклад не авторский, и текст решения об этом не врёт."""
        photo = PhotoFactory(uploaded_by=UserFactory())
        report = report_for(photo, reporter=UserFactory())
        contributor = UserFactory()

        assert resolve_author_reports(photo, contributor) == 1

        report.refresh_from_db()
        assert report.status == ReportStatus.RESOLVED
        assert report.resolution == "Сведения исправлены"
        assert report.resolved_by == contributor

    def test_moderator_edit_closes_correction(self):
        """Правка модератора тоже снимает уточнение, но текст другой."""
        photo = PhotoFactory(uploaded_by=UserFactory())
        report = report_for(photo, reporter=UserFactory())
        moderator = ModeratorFactory(moderated_sports=[photo.sport])

        assert resolve_author_reports(photo, moderator) == 1

        report.refresh_from_db()
        assert report.status == ReportStatus.RESOLVED
        assert report.resolution == "Сведения исправлены"

    def test_in_review_correction_is_closed_too(self):
        """Эскалированное уточнение правка тоже снимает."""
        photo = PhotoFactory(uploaded_by=UserFactory())
        report = report_for(photo, reporter=UserFactory())
        report.status = ReportStatus.IN_REVIEW
        report.save(update_fields=["status"])

        assert resolve_author_reports(photo, UserFactory()) == 1

        report.refresh_from_db()
        assert report.status == ReportStatus.RESOLVED

    def test_copyright_is_not_closed(self):
        """Нарушение прав правкой сведений не решается."""
        photo = PhotoFactory(uploaded_by=UserFactory())
        report = report_for(
            photo, reporter=UserFactory(), reason=ReportReason.COPYRIGHT
        )

        assert resolve_author_reports(photo, UserFactory()) == 0

        report.refresh_from_db()
        assert report.status == ReportStatus.NEW

    @pytest.mark.parametrize("status", [ReportStatus.RESOLVED, ReportStatus.REJECTED])
    def test_decided_reports_are_not_touched(self, status):
        """Решение модератора не переписывается правкой объекта."""
        photo = PhotoFactory(uploaded_by=UserFactory())
        report = report_for(photo, reporter=UserFactory())
        report.status = status
        report.resolution = "Решение модератора"
        report.save(update_fields=["status", "resolution"])

        assert resolve_author_reports(photo, UserFactory()) == 0

        report.refresh_from_db()
        assert report.status == status
        assert report.resolution == "Решение модератора"

    def test_report_of_another_object_is_not_closed(self):
        """Уточнение к другому фото правкой не закрывается."""
        photo = PhotoFactory(uploaded_by=UserFactory())
        other = PhotoFactory(uploaded_by=UserFactory())
        report = report_for(other, reporter=UserFactory())

        assert resolve_author_reports(photo, UserFactory()) == 0

        report.refresh_from_db()
        assert report.status == ReportStatus.NEW

    def test_history_records_closure(self):
        photo = PhotoFactory(uploaded_by=UserFactory())
        report = report_for(photo, reporter=UserFactory())
        before = report.history.count()

        resolve_author_reports(photo, UserFactory())

        assert report.history.count() == before + 1

    def test_moderation_action_is_not_written(self):
        """Правка — не решение модератора: журнал решений не размывается."""
        photo = PhotoFactory(uploaded_by=UserFactory())
        report_for(photo, reporter=UserFactory())

        resolve_author_reports(photo, UserFactory())

        assert ModerationAction.objects.count() == 0
