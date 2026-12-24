# pylint: disable=all
"""
Delete every LLM price that the price catalog or the Smarter LLM Price Checker set, both of which are removed.

The catalog's prices were knowingly out of date, and a wrong price is worse than none: a model without a price costs
nothing until an operator sets one. The prices that a person set (source ``human``) are kept. The deletion can't be
undone: the reverse does nothing.
"""

from django.db import migrations, models

RETIRED_SOURCES = ("catalog", "llm")
"""The sources of the prices that are deleted: the price catalog's, and the Smarter LLM Price Checker's."""


def delete_retired_prices(apps, schema_editor):
    """Delete the prices of the retired sources."""
    LLMPrices = apps.get_model("account", "LLMPrices")
    LLMPrices.objects.filter(source__in=RETIRED_SOURCES).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("account", "0025_charge_type_media"),
    ]

    operations = [
        migrations.RunPython(delete_retired_prices, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="llmprices",
            name="source",
            field=models.CharField(
                choices=[("catalog", "Price catalog"), ("llm", "Smarter LLM Price Checker"), ("human", "A person")],
                default="human",
                help_text="Who set the price.",
                max_length=20,
            ),
        ),
        migrations.AlterField(
            model_name="llmprices",
            name="source_url",
            field=models.URLField(
                blank=True,
                default="",
                help_text="The provider's page that publishes the model's price.",
                max_length=2048,
            ),
        ),
    ]
