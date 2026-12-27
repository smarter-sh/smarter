"""
The ``generate_example_manifests`` command, which writes an example manifest of every kind of resource to a folder.

A manifest is the YAML file that describes a Smarter resource. The documentation pages show one example at a time, which
suits someone who writes a manifest by hand. This command writes them all at once, for uses that need files, such as
comparing the examples of two versions of Smarter.

For example, ``manage.py generate_example_manifests`` writes ``llm_client.yaml``, ``guardrail.yaml``, ``secret.yaml``
and one file for each other kind to :data:`OUTPUT_FOLDER`. The examples are generated from the brokers' code by
``sam_example()``, the same function that the published API contract uses, so they always match the version that is
running.

The command only writes files. It creates no resources.
"""

import os

import yaml

from smarter.apps.backoffice.api.v1.contract.sam import sam_example, sam_models
from smarter.common.utils import to_snake_case
from smarter.lib import logging
from smarter.lib.django.management.base import SmarterCommand

logger = logging.getSmarterLogger(__name__)

OUTPUT_FOLDER = "/home/smarter_user/data/manifests/example_manifests"
"""
The folder in the container to which the command writes the manifests.

The Dockerfile creates it, and the Helm chart mounts it as writable.
"""


class Command(SmarterCommand):
    """
    Write an example manifest of every SAM kind, as YAML, into :data:`OUTPUT_FOLDER`.

    A manifest is the YAML file with which a user describes a resource, such as an LLMClient or a Secret. An example
    gives the user something to copy and change. The documentation pages show the examples one at a time, and this
    command saves them all.

    Run it with ``manage.py generate_example_manifests``. It takes no arguments, creates the folder if necessary, and
    overwrites the files of an earlier run. Each file is named after its kind in snake case, e.g. ``llm_client.yaml``.

    An example is the one that the CLI API's ``example-manifest`` route returns, without its read-only ``status``. It
    comes from ``sam_example()``, in ``smarter/apps/backoffice/api/v1/contract/sam.py``.
    """

    help = "Write an example manifest of every SAM kind, as YAML, into " + OUTPUT_FOLDER

    def handle(self, *args, **options):
        """
        Write the manifests.

        A kind whose example cannot be generated is logged as an error and skipped, and the command still succeeds.

        :param args: Unused.
        :param options: The command's options, which are ignored.
        """
        self.handle_begin()
        os.makedirs(OUTPUT_FOLDER, exist_ok=True)
        for kind in sam_models():
            try:
                manifest = sam_example(kind)
            # pylint: disable=broad-except
            except Exception as exc:
                logger.error(
                    "failed to make the example manifest of %s: %s",
                    kind,
                    exc,
                )
                continue
            file_name = to_snake_case(kind) + ".yaml"
            output_path = os.path.join(OUTPUT_FOLDER, file_name)
            with open(output_path, "w", encoding="utf-8") as file:
                yaml.dump(manifest, file, default_flow_style=False)
        self.handle_completed_success()
