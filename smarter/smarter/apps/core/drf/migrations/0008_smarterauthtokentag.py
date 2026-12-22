# pylint: disable=all
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    """Create the table of API keys' tags.

    0009 fills it from the keys' JSON lists, and 0010 replaces the lists with it. They are three migrations because
    MariaDB can't roll back a schema change: if one fails, only that one is left to repeat.
    """

    dependencies = [
        ("drf", "0007_smarterauthtoken_allowed_networks"),
        ("taggit", "0006_rename_taggeditem_content_type_object_id_taggit_tagg_content_8fc721_idx"),
    ]

    operations = [
        migrations.CreateModel(
            name="SmarterAuthTokenTag",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                (
                    "content_object",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="tagged_items",
                        to="drf.smarterauthtoken",
                    ),
                ),
                (
                    "tag",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="%(app_label)s_%(class)s_items",
                        to="taggit.tag",
                    ),
                ),
            ],
            options={
                "verbose_name": "API Key tag",
                "verbose_name_plural": "API Key tags",
                "constraints": [
                    models.UniqueConstraint(fields=("content_object", "tag"), name="drf_smarterauthtokentag_unique")
                ],
            },
        ),
    ]
