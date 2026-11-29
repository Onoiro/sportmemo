"""Тесты юридического контура: страницы, черновик, согласия, проверки.

Ключевые формулировки документов проверяются подстрокой: это
согласованные формулировки, и правка текста «своими словами» должна
уронить тест, а не пройти незамеченной.

Длинные фразы сверяются по тексту с схлопнутыми пробелами
(`plain_text`): в шаблоне строка переносится по ширине, и проверка
по «сырому» HTML зависела бы от места переноса, а не от смысла.
"""

import xml.etree.ElementTree as ET

import pytest
from django.core import mail
from django.core.checks import Tags, run_checks
from django.urls import reverse

from apps.accounts.models import User

pytestmark = pytest.mark.django_db

SITEMAP_NS = "http://www.sitemaps.org/schemas/sitemap/0.9"
SIGNUP_URL = "/accounts/signup/"
PROFILE_URL = "/accounts/profile/"

LEGAL_ROUTES = ["core:privacy", "core:terms", "core:data_deletion"]


def plain_text(html: str) -> str:
    """Текст страницы с схлопнутыми пробелами.

    Юридическая фраза может быть разбита переносом строки в шаблоне;
    на смысл это не влияет, а на поиск подстроки — влияет.
    """
    return " ".join(html.split())


SIGNUP_DATA = {
    "email": "legal@example.com",
    "display_name": "Новый",
    "password1": "very-secret-pass-42",
    "password2": "very-secret-pass-42",
    "terms_accepted": "on",
    "privacy_accepted": "on",
    "consent_pd": "on",
}

OPERATOR = "Иванов Иван Иванович"
CONTACT = "legal@example.com"


@pytest.fixture
def legal_settings(settings):
    """Реквизиты и режим черновика задаются явно.

    `.env` разработчика может содержать `LEGAL_DRAFT=False`, и проверка
    «баннер есть» прошла бы случайно, не проверив ничего.
    """
    settings.SPORTMEMO_LEGAL_OPERATOR_NAME = OPERATOR
    settings.SPORTMEMO_CONTACT_EMAIL = CONTACT
    settings.SPORTMEMO_LEGAL_DRAFT = True
    return settings


def locs(response):
    """Адреса из `<url><loc>` карты сайта."""
    root = ET.fromstring(response.content)
    return [node.text for node in root.iter(f"{{{SITEMAP_NS}}}loc")]


def sitemap_addresses(client):
    return locs(client.get("/sitemap-pages.xml"))


class TestLegalPages:
    @pytest.mark.parametrize("route", LEGAL_ROUTES)
    def test_page_opens_for_anonymous(self, client, route, legal_settings):
        assert client.get(reverse(route)).status_code == 200

    @pytest.mark.parametrize("route", LEGAL_ROUTES)
    def test_page_shows_operator_and_contact(self, client, route, legal_settings):
        html = client.get(reverse(route)).content.decode()

        assert OPERATOR in html
        assert CONTACT in html

    @pytest.mark.parametrize("route", LEGAL_ROUTES)
    def test_page_has_breadcrumbs(self, client, route, legal_settings):
        html = client.get(reverse(route)).content.decode()

        assert 'class="breadcrumbs' in html
        assert f'href="{reverse("core:home")}"' in html


class TestDraftMode:
    def test_draft_shows_banner(self, client, legal_settings):
        html = client.get(reverse("core:privacy")).content.decode()

        assert "Черновик документа" in html

    def test_draft_closes_page_from_index(self, client, legal_settings):
        html = client.get(reverse("core:privacy")).content.decode()

        assert 'name="robots"' in html
        assert "noindex" in html

    def test_draft_hides_pages_from_sitemap(self, client, legal_settings):
        addresses = sitemap_addresses(client)

        assert not any(address.endswith("/privacy/") for address in addresses)
        assert not any(address.endswith("/terms/") for address in addresses)
        assert not any(address.endswith("/data-deletion/") for address in addresses)

    def test_published_page_has_no_banner(self, client, legal_settings):
        legal_settings.SPORTMEMO_LEGAL_DRAFT = False

        html = client.get(reverse("core:privacy")).content.decode()

        assert "Черновик документа" not in html

    def test_published_page_is_indexable(self, client, legal_settings):
        legal_settings.SPORTMEMO_LEGAL_DRAFT = False

        html = client.get(reverse("core:privacy")).content.decode()

        assert "noindex" not in html

    @pytest.mark.parametrize("path", ["/privacy/", "/terms/", "/data-deletion/"])
    def test_published_pages_are_in_sitemap(self, client, legal_settings, path):
        legal_settings.SPORTMEMO_LEGAL_DRAFT = False

        addresses = sitemap_addresses(client)

        assert any(address.endswith(path) for address in addresses)

    def test_robots_does_not_block_legal_pages(self, client, legal_settings):
        legal_settings.SPORTMEMO_LEGAL_DRAFT = False

        text = client.get("/robots.txt").content.decode()

        assert "Disallow: /privacy/" not in text
        assert "Disallow: /terms/" not in text
        assert "Disallow: /data-deletion/" not in text


class TestDeployCheck:
    def check_ids(self):
        return [
            check.id
            for check in run_checks(
                tags=[Tags.security], include_deployment_checks=True
            )
        ]

    def test_open_signup_with_draft_is_an_error(self, legal_settings):
        legal_settings.SPORTMEMO_SIGNUP_OPEN = True
        legal_settings.SPORTMEMO_LEGAL_DRAFT = True

        assert "accounts.E001" in self.check_ids()

    def test_published_documents_pass_the_check(self, legal_settings):
        legal_settings.SPORTMEMO_SIGNUP_OPEN = True
        legal_settings.SPORTMEMO_LEGAL_DRAFT = False

        assert "accounts.E001" not in self.check_ids()

    def test_closed_signup_with_draft_passes_the_check(self, legal_settings):
        legal_settings.SPORTMEMO_SIGNUP_OPEN = False
        legal_settings.SPORTMEMO_LEGAL_DRAFT = True

        assert "accounts.E001" not in self.check_ids()


class TestSignupConsents:
    def test_three_document_links_are_rendered(self, client):
        html = client.get(SIGNUP_URL).content.decode()

        assert f'href="{reverse("core:terms")}"' in html
        assert f'href="{reverse("core:privacy")}"' in html
        assert f'href="{reverse("core:privacy")}#consent"' in html

    def test_links_open_in_new_tab(self, client):
        html = client.get(SIGNUP_URL).content.decode()

        assert html.count('target="_blank"') == 3

    def test_signup_stores_all_three_versions(self, client, settings):
        settings.SPORTMEMO_TERMS_VERSION = "2026-11-01"
        settings.SPORTMEMO_PRIVACY_POLICY_VERSION = "2026-11-02"
        settings.SPORTMEMO_CONSENT_PD_VERSION = "2026-11-03"

        client.post(SIGNUP_URL, SIGNUP_DATA)

        user = User.objects.get(email=SIGNUP_DATA["email"])
        assert user.terms_accepted_version == "2026-11-01"
        assert user.privacy_accepted_version == "2026-11-02"
        assert user.consent_pd_version == "2026-11-03"
        assert len(mail.outbox) == 1


class TestProfileConsents:
    def test_shows_links_and_accepted_versions(self, client, user, settings):
        settings.SPORTMEMO_TERMS_VERSION = "2026-10-01"
        settings.SPORTMEMO_PRIVACY_POLICY_VERSION = "2026-10-01"
        settings.SPORTMEMO_CONSENT_PD_VERSION = "2026-10-01"
        user.terms_accepted_version = "2026-10-01"
        user.privacy_accepted_version = "2026-10-01"
        user.save(
            update_fields=[
                "terms_accepted_version",
                "privacy_accepted_version",
            ]
        )
        client.force_login(user)

        html = client.get(PROFILE_URL).content.decode()

        assert f'href="{reverse("core:terms")}"' in html
        assert f'href="{reverse("core:privacy")}"' in html
        assert "версия 2026-10-01" in html

    def test_outdated_document_is_flagged(self, client, user, settings):
        settings.SPORTMEMO_TERMS_VERSION = "2026-12-01"
        user.terms_accepted_version = "2026-10-01"
        user.save(update_fields=["terms_accepted_version"])
        client.force_login(user)

        html = client.get(PROFILE_URL).content.decode()

        assert "Документ обновлён, ознакомьтесь" in html
        assert "2026-12-01" in html


class TestLegalLinks:
    def test_footer_links_to_all_documents(self, client):
        html = client.get(reverse("core:home")).content.decode()

        assert f'href="{reverse("core:privacy")}"' in html
        assert f'href="{reverse("core:terms")}"' in html
        assert f'href="{reverse("core:data_deletion")}"' in html

    def test_rules_links_to_documents(self, client):
        html = client.get(reverse("core:rules")).content.decode()

        assert f'href="{reverse("core:terms")}"' in html
        assert f'href="{reverse("core:privacy")}"' in html


class TestDataDeletionPage:
    def test_page_names_both_deadlines(self, client, legal_settings):
        html = client.get(reverse("core:data_deletion")).content.decode()

        assert "3 рабочих дней" in html
        assert "10 рабочих дней" in html

    def test_page_shows_contact(self, client, legal_settings):
        html = client.get(reverse("core:data_deletion")).content.decode()

        assert f"mailto:{CONTACT}" in html

    def test_page_links_to_delete_account_view(self, client, legal_settings):
        """Страница удаления существует, и документ ведёт на неё.

        Обратное правило («ссылки нет, пока страницы нет») держалось
        в 5.5; в 5.6 страница появилась, и документ обязан на неё
        ссылаться: иначе человек ищет форму удаления в переписке.
        """
        html = client.get(reverse("core:data_deletion")).content.decode()

        assert f'href="{reverse("accounts:delete")}"' in html


class TestEnglishLocale:
    def test_russian_text_is_declared_binding(self, client, legal_settings):
        # Язык задаётся заголовком, а не `translation.override`: middleware
        # активирует локаль из запроса и перекрывает ручной переключатель.
        html = client.get(
            reverse("core:privacy"), headers={"accept-language": "en"}
        ).content.decode()

        assert "The Russian text is the legally binding version." in html


class TestLegalWording:
    def test_privacy_has_full_consent_section(self, client, legal_settings):
        html = client.get(reverse("core:privacy")).content.decode()

        assert 'id="consent"' in html
        assert "Перечень данных" in html
        assert "Перечень действий" in html
        assert "распространение" in html
        assert "Срок действия" in html
        assert "Порядок отзыва" in html

    @pytest.mark.parametrize("route", ["core:privacy", "core:data_deletion"])
    def test_pages_name_the_ten_day_deadline(self, client, route, legal_settings):
        html = client.get(reverse(route)).content.decode()

        assert "10 рабочих дней" in html

    def test_terms_hold_the_licence_wording(self, client, legal_settings):
        html = client.get(reverse("core:terms")).content.decode()

        assert "неисключительную" in html
        assert "доведение до всеобщего сведения" in html
        assert "Исключительные права остаются у правообладателя" in html
        assert "публичный показ" not in html

    def test_terms_name_the_licence_term(self, client, legal_settings):
        """Срок лицензии указан явно.

        Без срока по п. 4 ст. 1235 ГК договор считается заключённым
        на пять лет, и архив через пять лет потерял бы право показывать
        снимки. Это не стилистика, а условие вечного архива.
        """
        html = client.get(reverse("core:terms")).content.decode()

        assert "в течение всего срока действия исключительного права" in plain_text(
            html
        )

    def test_privacy_names_the_database_location(self, client, legal_settings):
        """«Базы данных» и «территория Российской Федерации» — дословно.

        Эти слова ищут проверочные чек-листы по ч. 5 ст. 18 152-ФЗ.
        Про тестовый стенд в политике не пишем: пользователю это
        не нужно, а «синтетические данные» читаются как оправдание.
        """
        html = client.get(reverse("core:privacy")).content.decode()
        text = plain_text(html)

        assert "с использованием баз данных, находящихся на территории" in text
        assert "Российской Федерации" in text
        assert "синтетические данные" not in text

    @pytest.mark.parametrize("route", ["core:terms", "core:privacy"])
    def test_pages_do_not_cite_article_numbers(self, client, route, legal_settings):
        html = client.get(reverse(route)).content.decode()

        assert "ст. 152.1" not in html
        assert "п. 8 ч. 1 ст. 6" not in html

    @pytest.mark.parametrize("route", ["core:terms", "core:privacy"])
    def test_pages_hold_the_third_party_basis(self, client, route, legal_settings):
        html = client.get(reverse(route)).content.decode()

        assert "общественных и культурно-исторических целях" in html
        assert "фамилии несовершеннолетних" in html
        assert "геометки" in html
        assert "снимок или имя скрываются" in html

    @pytest.mark.parametrize("route", LEGAL_ROUTES)
    def test_pages_do_not_publish_tax_or_home_address(
        self, client, route, legal_settings
    ):
        html = client.get(reverse(route)).content.decode()

        assert "ИНН" not in html
