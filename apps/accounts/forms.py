"""Формы приложения accounts."""

from allauth.account import forms as allauth_forms
from django import forms
from django.conf import settings
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html
from django.utils.translation import gettext_lazy as _

from apps.accounts.models import User
from apps.core.forms import BootstrapFormMixin


class ProfileForm(BootstrapFormMixin, forms.ModelForm):
    """Профиль: меняется только «как к вам обращаться».

    Email и пароль меняются на своих страницах allauth: поле в профиле
    создало бы второе место, где то же значение правится иначе.
    """

    class Meta:
        model = User
        fields = ["display_name"]
        labels = {"display_name": _("Как к вам обращаться")}
        widgets = {"display_name": forms.TextInput(attrs={"autocomplete": "name"})}


class DeleteAccountForm(BootstrapFormMixin, forms.Form):
    """Подтверждение удаления аккаунта: чекбокс и текущий пароль.

    Пароль спрашивается, чтобы удаление с чужого открытого устройства
    не сработало по одной кнопке. У аккаунта, созданного в админке,
    пароля нет (`has_usable_password()` ложно), и требовать его значило бы
    запереть человека: поле в этом случае убирается совсем.
    """

    confirm = forms.BooleanField(
        label=_("Я понимаю, что аккаунт нельзя восстановить"),
        required=True,
    )
    password = forms.CharField(
        label=_("Текущий пароль"),
        required=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
    )

    def __init__(self, *args, user, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)
        if user.has_usable_password():
            self.fields["password"].required = True
        else:
            self.fields.pop("password")

    def clean_password(self):
        password = self.cleaned_data.get("password")
        if password and not self.user.check_password(password):
            raise forms.ValidationError(_("Неверный пароль."))
        return password


class LoginForm(BootstrapFormMixin, allauth_forms.LoginForm):
    """Форма входа без подсказки сброса под полем пароля.

    `allauth` кладёт ссылку «Забыли пароль?» в `help_text` поля, а вторая
    стоит в блоке `.auth-links` шаблона — две одинаковые ссылки на одной
    странице. Оставляем ту, что рядом с «Зарегистрироваться».
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["password"].help_text = ""


class ResetPasswordForm(BootstrapFormMixin, allauth_forms.ResetPasswordForm):
    pass


class ResetPasswordKeyForm(BootstrapFormMixin, allauth_forms.ResetPasswordKeyForm):
    pass


class ChangePasswordForm(BootstrapFormMixin, allauth_forms.ChangePasswordForm):
    pass


class SetPasswordForm(BootstrapFormMixin, allauth_forms.SetPasswordForm):
    pass


class AddEmailForm(BootstrapFormMixin, allauth_forms.AddEmailForm):
    pass


class ReauthenticateForm(BootstrapFormMixin, allauth_forms.ReauthenticateForm):
    pass


class SignupForm(BootstrapFormMixin, allauth_forms.SignupForm):
    """Регистрация: email + пароль, плюс обязательные согласия.

    Согласия фиксируются датой в момент регистрации: их наличие — юридическая
    защита проекта, а не UX-украшение, поэтому поля обязательные и не имеют
    значения по умолчанию. Подписи ставятся в `__init__`, потому что
    адреса документов берутся из `reverse`, а не из литерала.
    """

    display_name = forms.CharField(
        label=_("Как к вам обращаться"),
        max_length=150,
        required=False,
    )
    terms_accepted = forms.BooleanField(required=True)
    privacy_accepted = forms.BooleanField(required=True)
    consent_pd = forms.BooleanField(required=True)

    field_order = [
        "email",
        "display_name",
        "password1",
        "password2",
        "terms_accepted",
        "privacy_accepted",
        "consent_pd",
    ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["terms_accepted"].label = _consent_label(
            _("Я принимаю {}"),
            _("пользовательское соглашение"),
            reverse("core:terms"),
        )
        self.fields["privacy_accepted"].label = _consent_label(
            _("Я принимаю {}"),
            _("политику конфиденциальности"),
            reverse("core:privacy"),
        )
        self.fields["consent_pd"].label = _consent_label(
            _("Я даю {}"),
            _("согласие на обработку персональных данных"),
            f"{reverse('core:privacy')}#consent",
        )
        self.fields["consent_pd"].help_text = _(
            "Отозвать согласие можно письмом на {} с адреса, "
            "указанного при регистрации."
        ).format(settings.SPORTMEMO_CONTACT_EMAIL)

    def save(self, request):
        user = super().save(request)
        now = timezone.now()

        user.display_name = self.cleaned_data.get("display_name") or ""
        user.terms_accepted_at = now
        user.privacy_accepted_at = now
        user.consent_pd_at = now
        user.terms_accepted_version = settings.SPORTMEMO_TERMS_VERSION
        user.privacy_accepted_version = settings.SPORTMEMO_PRIVACY_POLICY_VERSION
        user.consent_pd_version = _current_consent_version()
        user.save(
            update_fields=[
                "display_name",
                "terms_accepted_at",
                "privacy_accepted_at",
                "consent_pd_at",
                "terms_accepted_version",
                "privacy_accepted_version",
                "consent_pd_version",
            ]
        )
        return user


def _consent_label(sentence, document, url):
    """Подпись чекбокса со ссылкой на юридический документ.

    Ссылка открывается в новой вкладке: переход в текущей потерял бы
    заполненную форму регистрации вместе с паролем.
    """
    link = format_html(
        '<a href="{}" target="_blank" rel="noopener">{}</a>',
        url,
        document,
    )
    return format_html(sentence, link)


def _current_consent_version() -> str:
    return settings.SPORTMEMO_CONSENT_PD_VERSION
