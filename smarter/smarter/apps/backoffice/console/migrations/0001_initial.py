# pylint: disable=all
"""
The console app's first migration, which replaces the three migrations of the app's former label, ``dashboard``.

The app was ``smarter.apps.backoffice.dashboard``, with the label ``dashboard``, until it was renamed. A database that
applied ``dashboard``'s migrations counts this one as applied, through ``replaces``, and keeps its tables and rows. A new
database runs it, and gets the same tables, under the same names. Each model's ``db_table`` is its former table's, so
that both databases are alike here: 0002 then renames the tables to the ``console`` label's.
"""

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models

import smarter.common.mixins.helper_mixin


class Migration(migrations.Migration):

    initial = True

    replaces = [
        ("dashboard", "0001_initial"),
        ("dashboard", "0002_onboardinghint"),
        ("dashboard", "0003_unique_constraints"),
    ]

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="EmailContactList",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", models.DateTimeField(auto_now_add=True, db_index=True, null=True)),
                ("updated_at", models.DateTimeField(auto_now=True, db_index=True, null=True)),
                ("email", models.EmailField(max_length=254, unique=True)),
            ],
            options={
                "verbose_name": "Email Contact",
                "verbose_name_plural": "Email Contacts",
                "db_table": "dashboard_emailcontactlist",
            },
            bases=(models.Model, smarter.common.mixins.helper_mixin.SmarterHelperMixin),
        ),
        migrations.CreateModel(
            name="OnboardingHint",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", models.DateTimeField(auto_now_add=True, db_index=True, null=True)),
                ("updated_at", models.DateTimeField(auto_now=True, db_index=True, null=True)),
                (
                    "hint",
                    models.CharField(
                        choices=[
                            ("sidebar_llmclients", "The sidebar's LLM Clients link"),
                            ("llmclient_weather", "The Get Weather LLMClient in the list of LLMClients"),
                            ("workbench_tour", "The guided tour of the Prompt Engineer's Workbench"),
                        ],
                        max_length=64,
                    ),
                ),
                (
                    "outcome",
                    models.CharField(
                        choices=[
                            ("clicked", "Clicked what the hint pointed to"),
                            ("dismissed", "Dismissed the hint"),
                            ("completed", "Completed the tour"),
                            ("visited", "Was already where the hint points to"),
                        ],
                        max_length=32,
                    ),
                ),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="onboarding_hints",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "verbose_name": "Onboarding Hint",
                "verbose_name_plural": "Onboarding Hints",
                "db_table": "dashboard_onboardinghint",
                "constraints": [
                    models.UniqueConstraint(fields=("user", "hint"), name="dashboard_onboardinghint_unique"),
                ],
            },
            bases=(models.Model, smarter.common.mixins.helper_mixin.SmarterHelperMixin),
        ),
    ]
