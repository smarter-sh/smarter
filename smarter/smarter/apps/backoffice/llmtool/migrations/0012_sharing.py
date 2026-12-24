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
        ("llmtool", "0011_extensionversion_tool_specs"),
    ]

    operations = [
        migrations.AddField(
            model_name="pluginmeta",
            name="sharing",
            field=models.CharField(
                blank=True,
                choices=[("private", "Private"), ("shared", "Shared")],
                default="private",
                max_length=16,
            ),
        ),
        share_smarter_resources("llmtool", "PluginMeta"),
        migrations.AlterField(
            model_name="pluginmeta",
            name="sharing",
            field=models.CharField(
                blank=True,
                choices=[("private", "Private"), ("shared", "Shared")],
                default="",
                max_length=16,
            ),
        ),
    ]
