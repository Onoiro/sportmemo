"""Тесты страницы «О проекте» (подэтап M-1).

Проверяем смысл, а не разметку: страница рассказывает о проекте, просит
помощь материалами и временем, а деньги — только добровольным взносом
без обещаний. Кнопка взноса появляется лишь при заданной ссылке: нерабочая
кнопка хуже её отсутствия. Отдельно держим запрет на таблицу расходов
и слово «спонсор» — к ним легко вернуться при правке текста.
"""

import re

import pytest
from django.urls import reverse

from tests.utils import without_language_switcher

pytestmark = pytest.mark.django_db

ABOUT_URL = reverse("core:about")
DONATE_URL = "https://pay.example.test/sportmemo"


def html_of(response):
    return response.content.decode()


def robots_content(html):
    match = re.search(r'<meta name="robots" content="([^"]*)"', html)
    return match.group(1) if match else None


class TestAboutPage:
    def test_page_is_open_to_anonymous(self, client):
        response = client.get(ABOUT_URL)

        assert response.status_code == 200
        assert ABOUT_URL == "/about/"

    def test_page_tells_who_and_why(self, client):
        html = html_of(client.get(ABOUT_URL))

        assert "Андрей Богатырёв" in html
        assert "info@sportmemo.ru" in html
        assert reverse("core:rules") in html
        assert reverse("photos:photo_upload") in html

    @pytest.mark.parametrize("marker", ["₽", "в месяц", "спонсор"])
    def test_page_does_not_promise_money_details(self, client, marker):
        html = html_of(client.get(ABOUT_URL))

        assert marker.lower() not in html.lower()

    def test_thanks_block_is_absent_until_first_person(self, client):
        html = html_of(client.get(ABOUT_URL))

        assert "Благодарности" not in html

    @pytest.mark.parametrize(
        "sentence",
        [
            "не подлежит возврату",
            "не влияет",
            "не даёт прав",
            "Проект ведёт",
        ],
    )
    def test_donation_disclaimer_is_next_to_the_button(self, client, sentence):
        html = html_of(client.get(ABOUT_URL))

        assert sentence in html

    def test_expenses_are_a_separate_sentence(self, client):
        """Двоеточие читалось как продолжение списка, нужна точка."""
        html = html_of(client.get(ABOUT_URL))

        assert "на свои личные средства. Сервер" in html
        assert "на свои личные средства: сервер" not in html

    def test_page_is_indexable(self, client):
        html = html_of(client.get(ABOUT_URL))

        assert robots_content(html) is None


class TestDonateButton:
    def test_no_button_without_donate_url(self, client, settings):
        settings.SPORTMEMO_DONATE_URL = ""
        html = html_of(client.get(ABOUT_URL))

        assert DONATE_URL not in html
        assert "Поддержать проект" not in html
        assert "info@sportmemo.ru" in html

    def test_button_links_to_donate_service(self, client, settings):
        settings.SPORTMEMO_DONATE_URL = DONATE_URL
        html = html_of(client.get(ABOUT_URL))

        assert f'href="{DONATE_URL}"' in html
        assert 'target="_blank"' in html
        assert 'rel="noopener"' in html


class TestLocalization:
    def test_english_about_has_no_russian_text(self, client):
        html = client.get(ABOUT_URL, headers={"accept-language": "en"}).content.decode()
        html = without_language_switcher(html)

        assert "Who and why" in html
        assert "How to help" in html
        assert "Andrey Bogatyrev" in html
        assert not any("а" <= char <= "я" for char in html)


class TestAboutLinks:
    def test_footer_on_home_links_to_about_page(self, client):
        html = html_of(client.get(reverse("core:home")))

        assert f'href="{ABOUT_URL}"' in html

    def test_sitemap_lists_about_page(self, client):
        response = client.get("/sitemap-pages.xml")

        assert response.status_code == 200
        assert "/about/" in html_of(response)
