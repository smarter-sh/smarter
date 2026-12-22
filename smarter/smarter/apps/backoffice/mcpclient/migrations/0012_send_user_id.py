# pylint: disable=all
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("mcpclient", "0011_sharing"),
    ]

    operations = [
        migrations.AddField(
            model_name="mcpclient",
            name="send_user_id",
            field=models.BooleanField(
                default=False,
                help_text="Send the id of the chat's signed-in user to the MCP server with each tool call, and offer its tools only in authenticated sessions.",
            ),
        ),
    ]
