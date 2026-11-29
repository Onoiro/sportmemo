"""Представления приложения accounts: профиль и удаление аккаунта."""

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.translation import gettext_lazy as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from apps.accounts.consents import consent_rows
from apps.accounts.forms import DeleteAccountForm, ProfileForm
from apps.accounts.services import anonymize_user
from apps.accounts.tasks import enqueue_account_deleted_email
from apps.core.seo import page_meta


@login_required
@require_http_methods(["GET", "POST"])
def profile(request):
    """Профиль: свои данные, согласия и ссылки на смену пароля и email.

    После сохранения — редирект на себя: обновление страницы не должно
    повторять отправку формы.
    """
    if request.method == "POST":
        form = ProfileForm(request.POST, instance=request.user)
        if form.is_valid():
            form.save()
            messages.success(request, _("Профиль обновлён"))
            return redirect("accounts:profile")
    else:
        form = ProfileForm(instance=request.user)

    context = {
        "profile_form": form,
        "person": request.user.person,
        "consent_rows": consent_rows(request.user),
        # Личный кабинет в поиске не нужен: он доступен только владельцу,
        # и в выдаче выглядел бы как ошибка.
        "meta": page_meta(request, title=_("Профиль"), noindex=True, nofollow=True),
        "breadcrumbs": [
            {"url": reverse("core:home"), "label": _("Главная")},
            {"label": _("Профиль")},
        ],
    }
    return render(request, "accounts/profile.html", context)


@login_required
@require_http_methods(["GET", "POST"])
@never_cache
def delete_account(request):
    """Удаление аккаунта: объяснение последствий и подтверждение.

    Страница не кэшируется: после удаления в ней нет смысла, а браузер
    с кнопкой «назад» не должен показать форму для уже стёртого аккаунта.

    `logout()` идёт после анонимизации, но до сообщения: сессия с прежним
    `_auth_user_id` продолжила бы жить, а сообщение об успехе надо положить
    уже в новую сессию — иначе его не видно на главной.
    """
    if request.method == "POST":
        form = DeleteAccountForm(request.POST, user=request.user)
        if form.is_valid():
            deleted = anonymize_user(request.user)
            logout(request)
            messages.success(request, _("Аккаунт удалён."))
            # Письмо ставится после анонимизации: адреса в базе уже нет,
            # поэтому он приходит снимком. Сбой очереди не отменяет
            # удаление — человек получает честное сообщение вместо
            # обещания, которое может не выполниться.
            if deleted and enqueue_account_deleted_email(deleted.email):
                messages.info(
                    request,
                    _("Подтверждение отправлено на прежний адрес почты."),
                )
            else:
                messages.info(
                    request,
                    _("Подтверждение отправить не удалось. Напишите на %(email)s.")
                    % {"email": settings.SPORTMEMO_CONTACT_EMAIL},
                )
            return redirect("core:home")
    else:
        form = DeleteAccountForm(user=request.user)

    context = {
        "form": form,
        "has_password": request.user.has_usable_password(),
        # Предупреждение про потерю админки: это аккаунт владельца, и решать
        # ему, но молча запереть себя снаружи нельзя.
        "is_superuser": request.user.is_superuser,
        "contact_email": settings.SPORTMEMO_CONTACT_EMAIL,
        "meta": page_meta(
            request,
            title=_("Удаление аккаунта"),
            noindex=True,
            nofollow=True,
        ),
        "breadcrumbs": [
            {"url": reverse("core:home"), "label": _("Главная")},
            {"url": reverse("accounts:profile"), "label": _("Профиль")},
            {"label": _("Удаление аккаунта")},
        ],
    }
    return render(request, "accounts/delete_account.html", context)
