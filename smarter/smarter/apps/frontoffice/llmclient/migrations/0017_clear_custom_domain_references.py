# pylint: disable=all
"""
Clear every reference to llmclient's custom domain tables, before 0018 moves custom domains to the customdomain app.

Custom domains moved to their own app, ``smarter.apps.core.customdomain``, with new tables, and no rows are copied: no
deployed platform had a custom domain. 0018 points ``LLMClient.custom_domain`` and ``LLMClient.subdomain`` at the
new tables, whose foreign keys the old ids would break, and drops the old tables. So this migration, first and on
its own (MariaDB commits each schema change at once, so a data step is kept apart from them):

- clears ``custom_domain`` and ``subdomain`` on every LLMClient,
- deletes the annotations and tags of the old models' rows, which are generic relations by content type, so
  dropping the tables would leave them behind, pointing at a model that no longer exists.

A local database's custom domain, e.g. the example manifests' ``example.com``, is applied again by
``manage.py initialize_platform``.
"""

from django.db import migrations

OLD_MODELS = ("llmclientcustomdomain", "llmclientcustomdomaindns")


def clear_custom_domain_references(apps, schema_editor):
    """
    Clear the LLMClients' custom domains, and delete the old models' annotations and tags.

    :param apps: The historical apps registry.
    :param schema_editor: Unused.
    """
    LLMClient = apps.get_model("llmclient", "LLMClient")
    ContentType = apps.get_model("contenttypes", "ContentType")
    Annotation = apps.get_model("annotation", "Annotation")
    TaggedItem = apps.get_model("taggit", "TaggedItem")

    LLMClient.objects.exclude(custom_domain=None, subdomain=None).update(custom_domain=None, subdomain=None)
    content_types = ContentType.objects.filter(app_label="llmclient", model__in=OLD_MODELS)
    Annotation.objects.filter(content_type__in=content_types).delete()
    TaggedItem.objects.filter(content_type__in=content_types).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("annotation", "0001_initial"),
        ("contenttypes", "0002_remove_content_type_name"),
        ("llmclient", "0016_llmclientvectorsearches"),
        ("taggit", "0006_rename_taggeditem_content_type_object_id_taggit_tagg_content_8fc721_idx"),
    ]

    operations = [
        # the custom domains, their annotations and tags are not restored: there is nothing to reverse.
        migrations.RunPython(clear_custom_domain_references, migrations.RunPython.noop),
    ]
