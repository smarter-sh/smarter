# pylint: disable=all
"""
Move RepositoryApply and RepositoryApplyManifest from the account app to the API app.

The account app's 0024 removes them from its state. This migration adds them to the API app's state, on their
existing tables, then renames the tables, and the manifests' unique constraint, to the API app's names. The rows are
kept.
"""

import django.db.models.deletion
from django.db import migrations, models

import smarter.common.mixins.helper_mixin


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ("account", "0024_move_repository_apply_to_api"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.CreateModel(
                    name="RepositoryApply",
                    fields=[
                        (
                            "id",
                            models.BigAutoField(
                                auto_created=True,
                                primary_key=True,
                                serialize=False,
                                verbose_name="ID",
                            ),
                        ),
                        (
                            "created_at",
                            models.DateTimeField(auto_now_add=True, db_index=True, null=True),
                        ),
                        (
                            "updated_at",
                            models.DateTimeField(auto_now=True, db_index=True, null=True),
                        ),
                        ("url", models.URLField(max_length=255)),
                        ("commit", models.CharField(blank=True, default="", max_length=64)),
                        (
                            "status",
                            models.CharField(
                                choices=[
                                    ("queued", "Waiting for a worker"),
                                    ("cloning", "Cloning the repository"),
                                    ("applying", "Applying the manifests"),
                                    (
                                        "finished",
                                        "Finished: each manifest was applied, skipped or failed",
                                    ),
                                    (
                                        "failed",
                                        "Failed as a whole, e.g. the repository couldn't be cloned",
                                    ),
                                ],
                                default="queued",
                                max_length=16,
                            ),
                        ),
                        ("error", models.TextField(blank=True, default="")),
                        ("completed_at", models.DateTimeField(blank=True, null=True)),
                        (
                            "user_profile",
                            models.ForeignKey(
                                on_delete=django.db.models.deletion.CASCADE,
                                related_name="repository_applies",
                                to="account.userprofile",
                            ),
                        ),
                    ],
                    options={
                        "db_table": "account_repositoryapply",
                        "verbose_name": "Repository Apply",
                        "verbose_name_plural": "Repository Applies",
                        "ordering": ("-created_at",),
                    },
                    bases=(models.Model, smarter.common.mixins.helper_mixin.SmarterHelperMixin),
                ),
                migrations.CreateModel(
                    name="RepositoryApplyManifest",
                    fields=[
                        (
                            "id",
                            models.BigAutoField(
                                auto_created=True,
                                primary_key=True,
                                serialize=False,
                                verbose_name="ID",
                            ),
                        ),
                        (
                            "created_at",
                            models.DateTimeField(auto_now_add=True, db_index=True, null=True),
                        ),
                        (
                            "updated_at",
                            models.DateTimeField(auto_now=True, db_index=True, null=True),
                        ),
                        ("position", models.PositiveIntegerField()),
                        ("path", models.CharField(max_length=1024)),
                        ("kind", models.CharField(max_length=64)),
                        ("name", models.CharField(blank=True, default="", max_length=255)),
                        (
                            "status",
                            models.CharField(
                                choices=[
                                    ("pending", "Pending"),
                                    ("applied", "Applied"),
                                    ("skipped", "Skipped"),
                                    ("failed", "Failed"),
                                ],
                                default="pending",
                                max_length=16,
                            ),
                        ),
                        ("message", models.TextField(blank=True, default="")),
                        ("output", models.TextField(blank=True, default="")),
                        (
                            "repository_apply",
                            models.ForeignKey(
                                on_delete=django.db.models.deletion.CASCADE,
                                related_name="manifests",
                                to="api.repositoryapply",
                            ),
                        ),
                    ],
                    options={
                        "db_table": "account_repositoryapplymanifest",
                        "verbose_name": "Repository Apply Manifest",
                        "verbose_name_plural": "Repository Apply Manifests",
                        "ordering": ("repository_apply", "position"),
                        "constraints": [
                            models.UniqueConstraint(
                                fields=("repository_apply", "position"),
                                name="account_repositoryapplymanifest_unique_position",
                            )
                        ],
                    },
                    bases=(models.Model, smarter.common.mixins.helper_mixin.SmarterHelperMixin),
                ),
            ],
            database_operations=[],
        ),
        migrations.AlterModelTable(name="repositoryapply", table=None),
        migrations.AlterModelTable(name="repositoryapplymanifest", table=None),
        migrations.AddConstraint(
            model_name="repositoryapplymanifest",
            constraint=models.UniqueConstraint(
                fields=("repository_apply", "position"),
                name="api_repositoryapplymanifest_unique_position",
            ),
        ),
        migrations.RemoveConstraint(
            model_name="repositoryapplymanifest",
            name="account_repositoryapplymanifest_unique_position",
        ),
    ]
