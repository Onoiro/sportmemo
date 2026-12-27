"""Ссылки «Поделиться» для страницы фото.

Адрес и текст приглашения собирает модуль, шаблон печатает готовое.
Так кодирование кириллицы живёт в одном месте: собранная в разметке
ссылка сломалась бы на первом же русском заголовке.

Делиться можно только опубликованным фото: у черновика ссылка ведёт
в 404, а приглашение «помогите опознать» раскрыло бы невидимый снимок.
"""

from dataclasses import dataclass
from urllib.parse import quote

from django.utils.translation import gettext as _

TELEGRAM_URL = "https://t.me/share/url?url={url}&text={text}"
WHATSAPP_URL = "https://wa.me/?text={text}"
VK_URL = "https://vk.com/share.php?url={url}&title={text}"
MAX_URL = "https://max.ru/:share?text={text}"


@dataclass(frozen=True)
class ShareLink:
    """Готовая ссылка: сеть, подпись, иконка и адрес с параметрами."""

    key: str
    label: str
    title: str
    icon: str
    url: str


def share_text() -> str:
    """Нейтральный текст ссылки: фото делят и не только ради опознания."""
    return str(_("Фото из архива SportMemo"))


def share_links(request, photo) -> tuple[ShareLink, ...]:
    """Четыре ссылки «Поделиться» или пустой кортеж у непубличного фото.

    Параметры кодируются `quote(..., safe="")`: кириллица в заголовке
    и в адресе иначе разорвала бы ссылку на первом пробеле.
    """
    if not photo.is_public:
        return ()

    absolute = request.build_absolute_uri(photo.get_absolute_url())
    text = share_text()
    url = quote(absolute, safe="")
    encoded_text = quote(text, safe="")

    return (
        ShareLink(
            key="telegram",
            label="Telegram",
            title=str(_("Поделиться в Telegram")),
            icon="bi-telegram",
            url=TELEGRAM_URL.format(url=url, text=encoded_text),
        ),
        ShareLink(
            key="whatsapp",
            label="WhatsApp",
            title=str(_("Поделиться в WhatsApp")),
            icon="bi-whatsapp",
            # WhatsApp принимает адрес и текст одним параметром.
            url=WHATSAPP_URL.format(text=quote(f"{text} {absolute}", safe="")),
        ),
        ShareLink(
            key="vk",
            label="ВКонтакте",
            title=str(_("Поделиться во ВКонтакте")),
            # Фирменной иконки ВКонтакте в Bootstrap Icons нет.
            icon="bi-chat-square-text",
            url=VK_URL.format(url=url, text=encoded_text),
        ),
        ShareLink(
            key="max",
            label="MAX",
            title=str(_("Поделиться в MAX")),
            # Фирменной иконки MAX в Bootstrap Icons нет.
            icon="bi-chat-dots",
            # MAX принимает адрес и текст одним параметром.
            url=MAX_URL.format(text=quote(f"{text} {absolute}", safe="")),
        ),
    )
