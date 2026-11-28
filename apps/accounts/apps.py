from django.apps import AppConfig


class AccountsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.accounts"
    verbose_name = "Пользователи"

    def ready(self):
        # Импорт регистрирует проверку `accounts.E001` (черновик документов
        # при открытой регистрации). Без импорта `check --deploy` её не увидит.
        from apps.accounts import checks  # noqa: F401
