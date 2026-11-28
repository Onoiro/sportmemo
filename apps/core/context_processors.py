"""Контекстные процессоры SportMemo."""

from django.conf import settings


def project_info(request):
    """Версия и имя проекта — доступны во всех шаблонах."""
    return {
        "SPORTMEMO_VERSION": settings.VERSION,
        "SPORTMEMO_SITE_NAME": "SportMemo",
        # Ссылка «Зарегистрироваться» на странице входа ведёт в тупик,
        # когда регистрация закрыта: страница отвечает «Регистрация закрыта».
        "SPORTMEMO_SIGNUP_OPEN": settings.SPORTMEMO_SIGNUP_OPEN,
        # Юридический контур: реквизиты оператора и версии документов
        # приходят из настроек, чтобы шаблон не держал ФИО и дату у себя.
        "SPORTMEMO_LEGAL_OPERATOR_NAME": settings.SPORTMEMO_LEGAL_OPERATOR_NAME,
        "SPORTMEMO_LEGAL_CONTACT_EMAIL": settings.SPORTMEMO_CONTACT_EMAIL,
        "SPORTMEMO_LEGAL_DRAFT": settings.SPORTMEMO_LEGAL_DRAFT,
        "SPORTMEMO_PRIVACY_POLICY_VERSION": settings.SPORTMEMO_PRIVACY_POLICY_VERSION,
        "SPORTMEMO_TERMS_VERSION": settings.SPORTMEMO_TERMS_VERSION,
        "SPORTMEMO_CONSENT_PD_VERSION": settings.SPORTMEMO_CONSENT_PD_VERSION,
    }


def seo_meta(request):
    """Безопасный дефолт метатегов: всё неописанное закрыто от индексации.

    Публичные представления передают в контекст свой полный словарь `meta`
    (из `apps.core.seo.page_meta`), и он перекрывает значение процессора:
    контекст представления в `Context.dicts` лежит выше вывода процессоров,
    а обход идёт от последнего к первому. Проверено на практике, не догадка.

    Дефолт намеренно осторожный: новая страница без метатегов не попадёт
    в поисковики, пока автор не опишет её явно. Обратная ошибка — служебная
    страница в выдаче — заметнее и неприятнее.
    """
    return {"meta": {"noindex": True}}
