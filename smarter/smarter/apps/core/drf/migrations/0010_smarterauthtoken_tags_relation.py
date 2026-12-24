# pylint: disable=all
import taggit.managers
from django.db import migrations


class Migration(migrations.Migration):
    """Replace the API keys' JSON list of tags, which 0009 copied, with the relation."""

    dependencies = [
        ("drf", "0009_copy_smarterauthtoken_tags"),
        ("taggit", "0006_rename_taggeditem_content_type_object_id_taggit_tagg_content_8fc721_idx"),
    ]

    operations = [
        migrations.RemoveField(
            model_name="smarterauthtoken",
            name="tags",
        ),
        migrations.AddField(
            model_name="smarterauthtoken",
            name="tags",
            field=taggit.managers.TaggableManager(
                blank=True,
                help_text="Tags for categorizing and organizing this resource.",
                through="drf.SmarterAuthTokenTag",
                to="taggit.Tag",
                verbose_name="Tags",
            ),
        ),
    ]
