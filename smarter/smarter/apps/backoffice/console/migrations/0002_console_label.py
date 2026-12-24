# pylint: disable=all
"""
Finish the rename of the app's label from ``dashboard`` to ``console``.

- Deletes ``EmailContactList``, the emails that the old landing page collected, which nothing reads, with its table.
- Renames ``OnboardingHint``'s table to ``console_onboardinghint``, and its unique constraint to
  ``console_onboardinghint_unique``.
- Moves ``OnboardingHint``'s content type to the ``console`` label, so that the permissions and admin log entries that
  point to it keep it, and deletes ``EmailContactList``'s with its permissions. A new database has no content types
  yet: Django creates them after the migrations, so there is nothing to move.
"""

from django.db import migrations, models


def move_content_types(apps, schema_editor):
    content_type_model = apps.get_model("contenttypes", "ContentType")
    former = content_type_model.objects.filter(app_label="dashboard")
    former.filter(model="emailcontactlist").delete()
    for content_type in former:
        already_moved = content_type_model.objects.filter(app_label="console", model=content_type.model)
        if already_moved.exists():
            content_type.delete()
            continue
        content_type.app_label = "console"
        content_type.save(update_fields=["app_label"])


def restore_content_types(apps, schema_editor):
    content_type_model = apps.get_model("contenttypes", "ContentType")
    content_type_model.objects.filter(app_label="console", model="onboardinghint").update(app_label="dashboard")


class Migration(migrations.Migration):

    dependencies = [
        ("console", "0001_initial"),
        ("contenttypes", "0002_remove_content_type_name"),
    ]

    operations = [
        migrations.DeleteModel(
            name="EmailContactList",
        ),
        # the new constraint first: MariaDB keeps an index on the foreign key's column at every step.
        migrations.AddConstraint(
            model_name="onboardinghint",
            constraint=models.UniqueConstraint(fields=("user", "hint"), name="console_onboardinghint_unique"),
        ),
        migrations.RemoveConstraint(
            model_name="onboardinghint",
            name="dashboard_onboardinghint_unique",
        ),
        migrations.AlterModelTable(
            name="onboardinghint",
            table=None,
        ),
        migrations.RunPython(move_content_types, restore_content_types),
    ]
