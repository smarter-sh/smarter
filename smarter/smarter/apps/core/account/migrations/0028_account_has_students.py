# pylint: disable=all
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("account", "0027_charge_type_compaction"),
    ]

    operations = [
        migrations.AddField(
            model_name="account",
            name="has_students",
            field=models.BooleanField(
                default=False,
                help_text="Whether the account is a course's, whose users are students. create_user emails each of them an API key, and none of them has more than one active key.",
            ),
        ),
    ]
