"""
The ``export_llmclient_architecture`` command, which writes an LLMClient's architecture as JSON.

The architecture is the tree of the SAM resources that the LLMClient is built from, which the workbench's Architecture
tab draws. smarter.sh shows the architectures of the platform's built-in LLMClients, which this command exports.

.. code-block:: console

    python manage.py export_llmclient_architecture --name math --public --output math.json
"""

from pathlib import Path

from django.core.management.base import CommandError

from smarter.apps.backoffice.console.dependency_tree import (
    DependencyTree,
    SAMDependencyTreeNode,
)
from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.common.const import SMARTER_ACCOUNT_NUMBER
from smarter.lib import json
from smarter.lib.django.management.base import SmarterCommand
from smarter.lib.typing import SmarterDictType


def public_tree(node: SAMDependencyTreeNode) -> SAMDependencyTreeNode:
    """
    Copy a tree without its owners and web console urls, for a public web page.

    The owners are people's names, and the urls are web console pages that need a login.

    :param node: The tree's root.
    :returns: The tree, with every node's ``owner``, ``url`` and ``detailUrl`` set to None.
    """
    return node.model_copy(
        update={
            "owner": None,
            "url": None,
            "detailUrl": None,
            "children": [public_tree(child) for child in node.children],
        }
    )


class Command(SmarterCommand):
    """Write an LLMClient's architecture as JSON, to a file or standard output."""

    help = (
        "Write an LLMClient's architecture, the tree of the SAM resources that it is built from, as the web "
        "console's Architecture tab receives it, as JSON. --public leaves out the owners and the web console "
        "urls, for a public web page such as smarter.sh's."
    )

    def add_arguments(self, parser):
        """
        Add the ``--name``, ``--account_number``, ``--public`` and ``--output`` options.

        :param parser: The command's argument parser.
        """
        parser.add_argument("--name", type=str, required=True, help="The LLMClient's name, e.g. math.")
        parser.add_argument(
            "--account_number",
            type=str,
            default=SMARTER_ACCOUNT_NUMBER,
            help=f"The account of the LLMClient. Default: {SMARTER_ACCOUNT_NUMBER}, the Smarter account.",
        )
        parser.add_argument("--public", action="store_true", help="Leave out the owners and the web console urls.")
        parser.add_argument("--output", type=str, default=None, help="A file to write. Default: standard output.")

    def handle(self, *args, **options):
        """
        Write the LLMClient's dependency tree, as its owner sees it, as JSON to ``--output`` or standard output.

        :param args: Unused positional arguments.
        :param options: The command's options: ``name``, ``account_number``, ``public`` and ``output``.
        :raises django.core.management.base.CommandError: when the account has no LLMClient of that name.
        """
        self.handle_begin()
        name = options["name"]
        account_number = options["account_number"]
        llmclient = LLMClient.objects.filter(name=name, user_profile__account__account_number=account_number).first()
        if llmclient is None:
            raise CommandError(f"No LLMClient {name} in account {account_number}.")

        # the tree is the one that the LLMClient's owner sees, who may read every resource of it.
        owner = llmclient.user_profile.user
        kind = SAMKinds.LLM_CLIENT.value
        tree = DependencyTree(owner).node(kind, llmclient)
        if options["public"]:
            tree = public_tree(tree)

        data: SmarterDictType = tree.model_dump(mode="json")
        text = json.dumps(data, indent=2) + "\n"
        if options["output"]:
            Path(options["output"]).write_text(text, encoding="utf-8")
            self.stdout.write(options["output"])
        else:
            self.stdout.write(text)
        self.handle_completed_success()
