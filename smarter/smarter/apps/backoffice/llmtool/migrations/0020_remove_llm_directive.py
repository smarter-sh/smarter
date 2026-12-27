# pylint: disable=all
from django.db import migrations, models


def replace_llm_directive(apps, schema_editor):
    """
    Give every plugin whose directive is ``llm`` the directive ``always``.

    Smarter never offered a plugin with the directive ``llm`` to the LLM. With ``always``, the LLM is offered the plugin,
    and decides from its description whether to use it.
    """
    PluginSelector = apps.get_model("llmtool", "PluginSelector")
    PluginSelector.objects.filter(directive="llm").update(directive="always")


class Migration(migrations.Migration):

    dependencies = [
        ("llmtool", "0019_plugindatafilelibrary_file_store"),
    ]

    operations = [
        migrations.RunPython(replace_llm_directive, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="pluginselector",
            name="directive",
            field=models.CharField(
                choices=[("search_terms", "search_terms"), ("always", "always")],
                default="search_terms",
                help_text="The selection strategy to use for this plugin.",
                max_length=255,
            ),
        ),
    ]
