"""Add the files that a person attaches to a message to PromptMedia: images, and documents with their text."""

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    """Add PromptMedia's document kind, and an attached file's name, status, text, size in pixels and pages."""

    dependencies = [
        ("prompt", "0016_prompt_is_permanent"),
    ]

    operations = [
        migrations.AddField("promptmedia", "is_attachment", models.BooleanField(default=False)),
        migrations.AddField("promptmedia", "name", models.CharField(blank=True, default="", max_length=255)),
        migrations.AddField(
            "promptmedia",
            "status",
            models.CharField(choices=[("ready", "Ready"), ("failed", "Failed")], default="ready", max_length=16),
        ),
        migrations.AddField("promptmedia", "error", models.CharField(blank=True, default="", max_length=255)),
        migrations.AddField("promptmedia", "text", models.TextField(blank=True, default="")),
        migrations.AddField("promptmedia", "width", models.PositiveIntegerField(blank=True, null=True)),
        migrations.AddField("promptmedia", "height", models.PositiveIntegerField(blank=True, null=True)),
        migrations.AddField(
            "promptmedia",
            "document",
            models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="pages",
                to="prompt.promptmedia",
            ),
        ),
        migrations.AlterField(
            "promptmedia",
            "kind",
            models.CharField(
                choices=[("image", "Image"), ("speech", "Speech"), ("document", "Document")], max_length=16
            ),
        ),
        migrations.AlterField("promptmedia", "object_key", models.CharField(blank=True, default="", max_length=1024)),
        migrations.AlterField("promptmedia", "content_type", models.CharField(max_length=128)),
    ]
