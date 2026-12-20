"""Админка пользователей."""

from django.contrib import admin, messages
from django.contrib.auth.admin import UserAdmin as DjangoUserAdmin
from django.urls import reverse
from django.utils.html import format_html
from django.utils.translation import gettext_lazy as _
from django.utils.translation import ngettext

from apps.accounts.models import User, UserRole
from apps.accounts.services import anonymize_user


@admin.register(User)
class UserAdmin(DjangoUserAdmin):
    list_display = (
        "email",
        "display_name",
        "role",
        "sport_scope",
        "is_trusted",
        "person",
        "is_active",
        "is_staff",
        "date_joined",
    )
    list_filter = (
        "role",
        "is_trusted",
        "moderated_sports",
        "is_active",
        "is_staff",
        "anonymized_at",
    )
    search_fields = ("email", "display_name", "person__last_name", "person__first_name")
    ordering = ("-date_joined",)
    filter_horizontal = ("moderated_sports", "groups", "user_permissions")
    readonly_fields = (
        "date_joined",
        "last_login",
        "anonymized_at",
        "terms_accepted_at",
        "privacy_accepted_at",
        "consent_pd_at",
        "moderation_account",
    )
    actions = ("anonymize_accounts",)

    fieldsets = (
        (None, {"fields": ("email", "password")}),
        (
            _("Профиль"),
            {"fields": ("display_name", "person", "moderation_account")},
        ),
        (
            _("Модерация"),
            {"fields": ("role", "is_trusted", "moderated_sports")},
        ),
        (
            _("Согласия"),
            {
                "fields": (
                    "terms_accepted_at",
                    "privacy_accepted_at",
                    "consent_pd_at",
                    "consent_pd_version",
                ),
            },
        ),
        (
            _("Права"),
            {
                "fields": (
                    "is_active",
                    "is_staff",
                    "is_superuser",
                    "groups",
                    "user_permissions",
                )
            },
        ),
        (_("Даты"), {"fields": ("last_login", "date_joined", "anonymized_at")}),
    )

    add_fieldsets = (
        (
            None,
            {
                "classes": ("wide",),
                "fields": ("email", "display_name", "password1", "password2"),
            },
        ),
    )

    @admin.display(description=_("Страница аккаунта"))
    def moderation_account(self, obj):
        """Ссылка на служебную страницу аккаунта.

        Для суперадмина — всегда при существующем pk, включая
        анонимизированного: история аккаунта нужна и после стирания
        персональных данных.
        """
        if obj is None or obj.pk is None:
            return "—"
        url = reverse("moderation:user_detail", args=[obj.pk])
        return format_html('<a href="{}">{}</a>', url, _("Аккаунт"))

    @admin.display(description=_("виды спорта"))
    def sport_scope(self, obj):
        """Область модератора для списка.

        M2M в `list_display` напрямую не вывести, а «все» и «—» читаются
        быстрее перечисления: админ и суперадмин видят всё, у остальных
        перечислены названия назначенных видов спорта.
        """
        if obj.is_superuser or obj.role == UserRole.ADMIN:
            return _("все")
        names = [sport.name for sport in obj.moderated_sports.all()]
        return ", ".join(names) if names else "—"

    # Роль, доверие и область — это права доступа. Модератор со `is_staff`
    # иначе назначил бы себе вид спорта и увидел чужие черновики, поэтому
    # раздел пользователей открыт только суперадмину.
    def has_module_permission(self, request):
        return request is not None and request.user.is_superuser

    def has_view_permission(self, request, obj=None):
        return request is not None and request.user.is_superuser

    def has_add_permission(self, request):
        return request is not None and request.user.is_superuser

    def has_change_permission(self, request, obj=None):
        return request is not None and request.user.is_superuser

    def has_delete_permission(self, request, obj=None):
        """Физическое удаление аккаунта запрещено.

        Строку `User` нельзя удалить: `Comment.author` и
        `ModerationAction.moderator` объявлены `PROTECT`, и архив важнее
        аккаунта (инвариант № 9). Вместо удаления есть действие
        «Анонимизировать аккаунт»: админка не должна падать на
        `ProtectedError`, а соблазна удалить строку быть не должно.
        """
        return False

    @admin.action(description=_("Анонимизировать аккаунт"))
    def anonymize_accounts(self, request, queryset):
        """Стереть персональные данные выбранных аккаунтов.

        Это путь удаления по письму: владелец проверил личность и жмёт
        действие. Письмо не отправляется — обращение уже идёт
        перепиской, и ответ уйдёт на живой адрес.
        """
        anonymized = 0
        for user in queryset:
            if anonymize_user(user) is not None:
                anonymized += 1
        self.message_user(
            request,
            ngettext(
                "%(count)d аккаунт анонимизирован.",
                "%(count)d аккаунтов анонимизировано.",
                anonymized,
            )
            % {"count": anonymized},
            messages.SUCCESS,
        )
