# pylint: disable=all
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("account", "0022_charge_journal_key"),
    ]

    operations = [
        migrations.AddField(
            model_name="account",
            name="use_shared_resources",
            field=models.BooleanField(
                default=True,
                help_text="Whether this account, and every account under it, may use what accounts outside its own subtree share. The Smarter account's resources are always shared.",
            ),
        ),
    ]
