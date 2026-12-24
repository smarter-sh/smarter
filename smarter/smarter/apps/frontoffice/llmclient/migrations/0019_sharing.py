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
        ("llmclient", "0018_move_custom_domain_to_customdomain_app"),
    ]

    operations = [
        migrations.AddField(
            model_name="llmclient",
            name="sharing",
            field=models.CharField(
                blank=True,
                choices=[("private", "Private"), ("shared", "Shared")],
                default="private",
                max_length=16,
            ),
        ),
        share_smarter_resources("llmclient", "LLMClient"),
        migrations.AlterField(
            model_name="llmclient",
            name="sharing",
            field=models.CharField(
                blank=True,
                choices=[("private", "Private"), ("shared", "Shared")],
                default="",
                max_length=16,
            ),
        ),
    ]
