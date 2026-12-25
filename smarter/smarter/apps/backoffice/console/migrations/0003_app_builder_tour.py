# pylint: disable=all
"""Add App Builder's guided tour to the choices of ``OnboardingHint.hint``."""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("console", "0002_console_label"),
    ]

    operations = [
        migrations.AlterField(
            model_name="onboardinghint",
            name="hint",
            field=models.CharField(
                choices=[
                    ("sidebar_llmclients", "The sidebar's LLM Clients link"),
                    ("llmclient_weather", "The Get Weather LLMClient in the list of LLMClients"),
                    ("workbench_tour", "The guided tour of the Prompt Engineer's Workbench"),
                    ("app_builder_tour", "The guided tour of App Builder"),
                ],
                max_length=64,
            ),
        ),
    ]
