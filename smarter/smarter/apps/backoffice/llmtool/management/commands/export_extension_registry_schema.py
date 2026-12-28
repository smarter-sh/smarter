"""
``manage.py export_extension_registry_schema``: write the JSON Schema of the extension registry's index.

Copy the file to the extension registry's ``schema/`` directory, where its CI validates the index against it. The
index's models are in :mod:`smarter.apps.backoffice.llmtool.extension.registry`.
"""

from smarter.apps.backoffice.llmtool.extension.registry import (
    INDEX_SCHEMA_PATH,
    index_json_schema,
)
from smarter.lib import json
from smarter.lib.django.management.base import SmarterCommand


class Command(SmarterCommand):
    """Write the JSON Schema of the registry's index, and print its path."""

    help = (
        "Write the JSON Schema of the Smarter Extension registry's index.json to "
        "smarter/apps/backoffice/llmtool/extension/registry-index.schema.json. Copy it to the registry's schema/ directory."
    )

    def handle(self, *args, **options):
        """
        Write the registry index's JSON Schema to ``INDEX_SCHEMA_PATH``, and print its path.

        :param args: Unused.
        :param options: The parsed command line options.
        """
        self.handle_begin()
        INDEX_SCHEMA_PATH.write_text(json.dumps(index_json_schema(), indent=2) + "\n", encoding="utf-8")
        self.stdout.write(str(INDEX_SCHEMA_PATH))
        self.handle_completed_success()
