"""Признак анонимизированного аккаунта (подэтап 5.6).

Удаление аккаунта — анонимизация, а не `DELETE`: комментарии и журнал
модерации держат `PROTECT`. Признак нужен сервису для идемпотентности,
подписям и админке, поэтому живёт полем, а не проверкой email.
"""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0005_consent_versions"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="anonymized_at",
            field=models.DateTimeField(
                blank=True,
                db_index=True,
                null=True,
                verbose_name="аккаунт анонимизирован",
            ),
        ),
    ]
