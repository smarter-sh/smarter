"""Add Prompt.is_permanent, which keeps a chat session from the prompt history's purge."""

from django.db import migrations, models


class Migration(migrations.Migration):
    """Add Prompt.is_permanent: False for every session that exists."""

    dependencies = [
        ("prompt", "0015_promptmedia"),
    ]

    operations = [
        migrations.AddField(
            model_name="prompt",
            name="is_permanent",
            field=models.BooleanField(default=False),
        ),
    ]
