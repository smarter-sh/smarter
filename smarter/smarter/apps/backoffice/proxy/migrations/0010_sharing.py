# pylint: disable=all
"""
Add sharing: who may see each Proxy.

Every existing Proxy stays shared, because applications already call it with the api keys of its owner's
colleagues. The other kinds' existing resources become private. A new Proxy is private, like any new resource.
"""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("proxy", "0009_delete_proxyrequestrecord"),
    ]

    operations = [
        migrations.AddField(
            model_name="proxy",
            name="sharing",
            field=models.CharField(
                blank=True,
                choices=[("private", "Private"), ("shared", "Shared")],
                default="shared",
                max_length=16,
            ),
        ),
        migrations.AlterField(
            model_name="proxy",
            name="sharing",
            field=models.CharField(
                blank=True,
                choices=[("private", "Private"), ("shared", "Shared")],
                default="",
                max_length=16,
            ),
        ),
    ]
