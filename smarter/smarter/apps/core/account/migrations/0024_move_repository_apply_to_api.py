# pylint: disable=all
"""
Move RepositoryApply and RepositoryApplyManifest to the API app.

This removes them from the account app's state only: their tables and rows stay, and the API app's 0001 takes
them over.
"""

from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ("account", "0023_account_use_shared_resources"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.DeleteModel(name="RepositoryApplyManifest"),
                migrations.DeleteModel(name="RepositoryApply"),
            ],
            database_operations=[],
        ),
    ]
