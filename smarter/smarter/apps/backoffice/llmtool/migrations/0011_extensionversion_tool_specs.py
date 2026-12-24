# pylint: disable=all
"""
Save each Extension version's tools with it, so that the app never imports an Extension's code to list them.

A version that is already installed has none saved: ``install_official_extensions``, or the first prompt that uses the
Extension, fills them in (:func:`smarter.apps.backoffice.llmtool.extension.inspection.tool_specs_for`).
"""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("llmtool", "0010_unique_constraints"),
    ]

    operations = [
        migrations.AddField(
            model_name="extensionversion",
            name="tool_specs",
            field=models.JSONField(
                blank=True,
                help_text="The version's tools, as its code described them in the Extension worker. Empty until it is inspected.",
                null=True,
            ),
        ),
        migrations.AlterField(
            model_name="extension",
            name="error",
            field=models.TextField(blank=True, default="", help_text="The last error from installing the extension."),
        ),
        migrations.AlterField(
            model_name="extensionresource",
            name="managed",
            field=models.BooleanField(
                default=True, help_text="Whether it came from the package's manifests/ directory."
            ),
        ),
    ]
