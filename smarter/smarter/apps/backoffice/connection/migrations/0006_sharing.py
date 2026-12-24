# pylint: disable=all
"""
Add sharing: who may see each of the app's resources.

Every existing resource becomes private, until its owner applies its manifest with sharing: shared, except the
Smarter account's, which every account uses, and which stay shared.
"""

from django.db import migrations, models

from smarter.apps.core.account.migrations.utils.sharing import share_smarter_resources


class Migration(migrations.Migration):

    dependencies = [
        ("connection", "0005_sqlconnection_ssl_pem_help_text"),
    ]

    operations = [
        migrations.AddField(
            model_name="connectionbase",
            name="sharing",
            field=models.CharField(
                blank=True,
                choices=[("private", "Private"), ("shared", "Shared")],
                default="private",
                max_length=16,
            ),
        ),
        share_smarter_resources("connection", "ConnectionBase"),
        migrations.AlterField(
            model_name="connectionbase",
            name="sharing",
            field=models.CharField(
                blank=True,
                choices=[("private", "Private"), ("shared", "Shared")],
                default="",
                max_length=16,
            ),
        ),
    ]
