"""Переключатель языка: маршрут, cookie и возврат на ту же страницу.

Язык меняет штатное представление Django `set_language`: оно ставит cookie
и редиректит назад. Проверяем, что маршрут подключён, форма в шапке шлёт
POST с защитой от чужого `next`, а cookie в dev носит префикс проекта.
"""

import pytest
from django.conf import settings

from config.settings import cookie_name

pytestmark = pytest.mark.django_db

SET_LANGUAGE_URL = "/i18n/setlang/"


class TestSwitcherMarkup:
    """Форма переключателя стоит в шапке и возвращает на ту же страницу."""

    def test_navbar_has_language_form(self, client):
        html = client.get("/").content.decode()

        assert f'action="{SET_LANGUAGE_URL}"' in html
        assert 'name="language" value="ru"' in html
        assert 'name="language" value="en"' in html
        assert 'name="csrfmiddlewaretoken"' in html

    def test_form_returns_to_current_page(self, client):
        html = client.get("/teams/").content.decode()

        assert 'name="next" value="/teams/"' in html

    def test_language_names_are_not_translated(self, client):
        """Человек ищет свой язык на своём языке, а не на текущем."""
        html = client.get("/").content.decode()

        assert "Русский" in html
        assert "English" in html


class TestLanguageSwitch:
    """POST на `set_language` меняет язык и cookie."""

    def test_switch_to_english(self, client):
        client.post(SET_LANGUAGE_URL, {"language": "en", "next": "/"})
        response = client.get("/")
        html = response.content.decode()

        assert client.cookies[settings.LANGUAGE_COOKIE_NAME].value == "en"
        assert '<html lang="en"' in html
        assert "Teams" in html

    def test_switch_back_to_russian(self, client):
        client.post(SET_LANGUAGE_URL, {"language": "en", "next": "/"})
        client.post(SET_LANGUAGE_URL, {"language": "ru", "next": "/"})
        html = client.get("/").content.decode()

        assert '<html lang="ru"' in html
        assert "Команды" in html

    def test_returns_to_the_same_page(self, client):
        response = client.post(SET_LANGUAGE_URL, {"language": "en", "next": "/teams/"})

        assert response.status_code == 302
        assert response["Location"] == "/teams/"

    def test_unknown_language_keeps_default(self, client):
        """Опечатка в языке не должна давать ошибку или пустую страницу."""
        client.post(SET_LANGUAGE_URL, {"language": "xx", "next": "/"})

        assert settings.LANGUAGE_COOKIE_NAME not in client.cookies

    def test_foreign_next_is_ignored(self, client):
        """Открытый редирект не должен уводить на чужой хост."""
        response = client.post(
            SET_LANGUAGE_URL,
            {"language": "en", "next": "https://evil.example/steal"},
        )

        assert response["Location"] == "/"

    def test_get_does_not_change_language(self, client):
        """GET только редиректит: состояние меняет лишь POST."""
        response = client.get(SET_LANGUAGE_URL)

        assert response.status_code == 302
        assert settings.LANGUAGE_COOKIE_NAME not in response.cookies


class TestLanguageCookieName:
    """Имя cookie разводит соседние проекты на `localhost`.

    Та же причина, что у сессии и CSRF: cookie не различаются по порту,
    и соседний проект на другом порту гасит чужую cookie. На сервере сайт
    один, поэтому там остаётся штатное имя. Значение проверяется через
    функцию, а не через `settings.DEBUG`: pytest-django принудительно
    выключает отладку, и настройка посчитана ещё при импорте модуля.
    """

    def test_dev_gets_own_language_cookie(self):
        name = cookie_name(
            "", debug=True, prod="django_language", dev="sportmemo_language"
        )

        assert name == "sportmemo_language"

    def test_server_keeps_default_language_cookie(self):
        name = cookie_name(
            "", debug=False, prod="django_language", dev="sportmemo_language"
        )

        assert name == "django_language"

    def test_project_uses_one_of_the_two_names(self):
        """Опечатка в настройке не должна проходить молча."""
        assert settings.LANGUAGE_COOKIE_NAME in {
            "sportmemo_language",
            "django_language",
        }
