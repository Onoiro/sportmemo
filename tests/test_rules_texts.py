"""Тесты формулировок правил и обратной связи.

Поведение 6.1–6.7 уже работает, а старый текст описывал прежний сервис:
одну ссылку «Сообщить об ошибке» и полноту подписи как критерий проверки.
Эти тесты держат слова в согласии с кодом: неполная подпись — норма,
у обратной связи два адресата, а лимит вклада назван без чисел, чтобы
текст не устарел после смены константы.
"""

import pytest
from django.urls import reverse

from tests.factories import ModeratorFactory, PhotoFactory, TeamFactory
from tests.test_legal import plain_text

pytestmark = pytest.mark.django_db

RULES_URL = reverse("core:rules")
TERMS_URL = reverse("core:terms")
DELETION_URL = reverse("core:data_deletion")
QUEUE_URL = reverse("moderation:queue")


def page_text(client, url):
    return plain_text(client.get(url).content.decode())


class TestRulesWording:
    """Правила объясняют вклад сообщества и две дороги обратной связи."""

    def test_contribution_is_described(self, client):
        text = page_text(client, RULES_URL)

        assert "Дополнить пустые сведения может любой вошедший" in text

    def test_identify_page_is_linked(self, client):
        html = client.get(RULES_URL).content.decode()
        text = plain_text(html)

        assert "Помогите опознать" in text
        assert f'href="{reverse("photos:identify")}"' in html

    def test_both_feedback_links_are_named(self, client):
        text = page_text(client, RULES_URL)

        assert "Уточнить сведения" in text
        assert "Сообщить о нарушении" in text

    def test_old_wording_is_gone(self, client):
        text = page_text(client, RULES_URL)

        assert "Сообщить об ошибке" not in text
        assert "заполнена ли подпись" not in text

    def test_limit_is_named_without_numbers(self, client):
        """Числа лимита изменятся — текст обязан остаться верным."""
        text = page_text(client, RULES_URL)

        assert "суточный предел" in text
        assert "30 полей" not in text
        assert "20 людей" not in text

    def test_minor_surname_rule_is_untouched(self, client):
        """Формулировку про первую букву владелец решил не менять."""
        text = page_text(client, RULES_URL)

        assert "первая буква фамилии" in text

    def test_claim_is_described(self, client):
        """Правила объясняют, как открыть свою карточку и что она даёт."""
        text = page_text(client, RULES_URL)

        assert "нажмите «Это я»" in text
        assert "Расскажите о себе: город, команда, годы" in text
        assert "Заявку проверит модератор и может написать вам на почту" in text
        assert "правите свою карточку сами" in text
        assert (
            "Фамилию несовершеннолетнего по-прежнему открывает только модератор" in text
        )


class TestTermsWording:
    """Соглашение знает о вкладе и не повторяет старые слова."""

    def test_terms_describe_contribution(self, client):
        text = page_text(client, TERMS_URL)

        assert "Дополняя подписи" in text
        assert "на тех же условиях, что и автор материала" in text
        assert "достоверны в пределах его знаний" in text

    def test_terms_have_no_stale_wording(self, client):
        text = page_text(client, TERMS_URL)

        assert "Сообщить об ошибке" not in text
        assert "заполнена ли подпись" not in text

    def test_terms_keep_the_minor_surname_rule(self, client):
        text = page_text(client, TERMS_URL)

        assert "до первой буквы" in text


class TestRejectHint:
    """Форма отклонения говорит, что неполная подпись — не причина."""

    def test_queue_shows_the_hint(self, client, baseball):
        moderator = ModeratorFactory(
            email="rules-moderator@example.com", moderated_sports=[baseball]
        )
        TeamFactory(sport=baseball)
        client.force_login(moderator)

        text = page_text(client, QUEUE_URL)

        assert "Неполная подпись — не причина отклонять" in text


class TestNoStaleWording:
    """Ни на одной отрендеренной странице нет старого названия ссылки."""

    @pytest.mark.parametrize("url", [RULES_URL, TERMS_URL, DELETION_URL])
    def test_legal_pages(self, client, url):
        assert "Сообщить об ошибке" not in page_text(client, url)

    def test_report_form(self, client):
        photo = PhotoFactory()
        url = f"{reverse('moderation:report_add')}?target=photo&object_id={photo.pk}"

        assert "Сообщить об ошибке" not in page_text(client, url)
