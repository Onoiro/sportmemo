"""Версии соглашения и политики рядом с версией согласия на ПД.

До этого подэтапа хранилась версия одного документа из трёх: в профиле
человек видел одну дату, и аудит не мог ответить, какой редакции
соглашения и политики он согласился. Поля пустые по умолчанию: у старых
аккаунтов версии нет, и придумывать её нельзя.
"""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0004_trusted_and_backfill"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="terms_accepted_version",
            field=models.CharField(
                blank=True, max_length=20, verbose_name="версия соглашения"
            ),
        ),
        migrations.AddField(
            model_name="user",
            name="privacy_accepted_version",
            field=models.CharField(
                blank=True, max_length=20, verbose_name="версия политики"
            ),
        ),
    ]
