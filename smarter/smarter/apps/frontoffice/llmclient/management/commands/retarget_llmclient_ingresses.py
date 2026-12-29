"""
The ``retarget_llmclient_ingresses`` command, which updates ingresses that refer to the api's old Kubernetes Service.

``manage.py initialize_platform`` runs it on every deployment of the platform. A second run changes nothing.
"""

from smarter.apps.frontoffice.llmclient.tasks.retarget_ingresses import (
    retarget_llmclient_ingresses,
)
from smarter.lib.django.management.base import SmarterCommand


class Command(SmarterCommand):
    """
    Update the ingresses of deployed LLMClients that refer to the api's old Service, or list them with ``--dry-run``.

    See :mod:`smarter.apps.frontoffice.llmclient.tasks.retarget_ingresses`.
    """

    help = (
        "Rewrite the ingress of each deployed LLMClient host that still sends its requests to the api's old "
        "Kubernetes Service, smarter, so that it names smarter-api. initialize_platform runs this. Use --dry-run "
        "to list the ingresses without changing them."
    )

    def add_arguments(self, parser):
        """
        Add the ``--dry-run`` option.

        :param parser: The command's argument parser.
        """
        parser.add_argument("--dry-run", action="store_true", help="List the ingresses, but change nothing.")

    def handle(self, *args, **options):
        """
        Update the ingresses, or list them, and print each host and the total.

        :param args: Positional arguments, which are ignored.
        :param options: The parsed options, of which ``dry_run`` is used.
        """
        self.handle_begin()
        dry_run = options["dry_run"]
        hosts = retarget_llmclient_ingresses(dry_run=dry_run)
        verb = "Would retarget" if dry_run else "Retargeted"
        for host in hosts:
            self.stdout.write(f"{verb} the ingress of {host}")
        self.stdout.write(self.style.SUCCESS(f"{verb} {len(hosts)} LLMClient ingresses."))
        self.handle_completed_success()
