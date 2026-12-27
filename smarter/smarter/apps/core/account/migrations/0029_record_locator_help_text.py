# pylint: disable=all
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("account", "0028_account_has_students"),
    ]

    operations = [
        migrations.AlterField(
            model_name="aggregatedcharges",
            name="resource_locator",
            field=models.CharField(
                db_index=True,
                help_text="The TimestampedModel.record_locator of the resource that this charge is associated with.",
                max_length=255,
            ),
        ),
        migrations.AlterField(
            model_name="charge",
            name="resource_locator",
            field=models.CharField(
                db_index=True,
                help_text="The TimestampedModel.record_locator of the resource that this charge is associated with.",
                max_length=255,
            ),
        ),
        migrations.AlterField(
            model_name="resourceconstraint",
            name="resource_locator",
            field=models.CharField(
                db_index=True,
                help_text="The TimestampedModel.record_locator of the resource that this constraint is associated with.",
                max_length=255,
            ),
        ),
        migrations.AlterField(
            model_name="resourcelock",
            name="resource_locator",
            field=models.CharField(
                db_index=True,
                help_text="The TimestampedModel.record_locator of the resource that this lock is associated with.",
                max_length=255,
            ),
        ),
    ]
