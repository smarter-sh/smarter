"""
``manage.py export_api_contract``: write the files that describe the Smarter api to programs.

They are the JSON Schema and an example of each kind of manifest, and the api's OpenAPI document. The files are
committed, and the SDKs, the cli and the web console copy them, so a test fails when one is out of date.
``make api-contract`` runs the command in the container, and copies the files to the working tree.
"""

from smarter.apps.backoffice.api.v1.contract.const import OPENAPI_PATH, SAM_SCHEMA_DIR
from smarter.apps.backoffice.api.v1.contract.openapi import write_openapi
from smarter.apps.backoffice.api.v1.contract.sam import write_sam_schemas
from smarter.lib.django.management.base import SmarterCommand


class Command(SmarterCommand):
    """
    Write the api contract's files.

    The command writes the JSON Schema and an example of every SAM kind to ``sam/<Kind>.schema.json`` and
    ``sam/<Kind>.example.json``, and the OpenAPI document to ``openapi.json``, in
    :mod:`smarter.apps.backoffice.api.v1.contract`, or where ``--sam-dir`` and ``--openapi`` say. Run it after changing
    a SAM model, or a route of the api, and commit the files.
    """

    help = "Write the SAM JSON Schemas and examples, and the Smarter api's OpenAPI document."

    def add_arguments(self, parser):
        """
        Add the ``--sam-dir`` and ``--openapi`` options.

        :param parser: The command's argument parser.
        """
        parser.add_argument("--sam-dir", default=SAM_SCHEMA_DIR, help="The folder of the SAM JSON Schemas.")
        parser.add_argument("--openapi", default=OPENAPI_PATH, help="The OpenAPI document's file.")

    def handle(self, *args, **options):
        """
        Write the SAM JSON Schemas and examples, and the OpenAPI document, and print each file's path.

        :param options: The command's options, ``sam_dir`` and ``openapi``.
        """
        self.handle_begin()
        paths = write_sam_schemas(options["sam_dir"])
        paths.append(write_openapi(options["openapi"]))
        for path in paths:
            self.stdout.write(path)
        self.handle_completed_success(msg=f"Wrote the Smarter api contract: {len(paths)} files")
