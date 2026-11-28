"""Проверки Django для аккаунтов.

Проверка живёт в `checks.py`, а не в представлении: `manage.py check
--deploy` — штатная точка, где Django спрашивает «можно ли это пускать
в бой». Если правило поставить только в форме регистрации, деплой
пройдёт молча, а человек зарегистрируется под непроверенным документом.
"""

from django.conf import settings
from django.core.checks import Error, Tags, register

# Идентификатор проверки стабилен: на него ссылаются README и чек-лист
# деплоя. Менять его — значит ломать ссылки в документации.
LEGAL_DRAFT_WITH_SIGNUP = "accounts.E001"


@register(Tags.security, deploy=True)
def check_legal_draft_with_signup(app_configs, **kwargs):
    """Регистрация открыта, а юридические документы — черновик.

    Это ошибка, а не предупреждение: согласие на обработку данных под
    документом с пометкой «черновик» не является информированным,
    и 152-ФЗ такое согласие не защищает.

    В dev проверка молчит: `--deploy` там не запускается, а если
    запускается, человек сам решил проверить боевые настройки.
    """
    if not settings.SPORTMEMO_LEGAL_DRAFT:
        return []
    if not settings.SPORTMEMO_SIGNUP_OPEN:
        return []

    return [
        Error(
            "Регистрация открыта, а юридические документы в статусе «черновик».",
            hint=(
                "Утвердите тексты и выставьте LEGAL_DRAFT=False. "
                "Пока документы не утверждены, закройте регистрацию: "
                "SIGNUP_OPEN=False."
            ),
            id=LEGAL_DRAFT_WITH_SIGNUP,
        )
    ]
