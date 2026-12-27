"""
The ``sync_infrastructure_inventory`` command: reconcile the ledger with the Kubernetes cluster immediately.

A Celery task does the same every 15 minutes (:mod:`smarter.apps.core.infrastructure.tasks`). ``manage.py
initialize_platform`` runs this command so that a new platform's ledger is complete at once, and an operator can run it
to see the result of the reconciliation.

.. code-block:: console

    python manage.py sync_infrastructure_inventory
"""

from smarter.apps.core.infrastructure.services.inventory import (
    KUBERNETES_SOURCES,
    sync_inventory,
)
from smarter.common.conf import smarter_settings
from smarter.lib.django.management.base import SmarterCommand


class Command(SmarterCommand):
    """
    Discover the resources of the platform's Kubernetes cluster, record them in the ledger, and print the counts.

    The command only reads the cloud and the cluster. It has no options. If nothing can be listed, e.g. because no
    cluster is configured, it prints a warning and still succeeds: the ledger is left unchanged rather than emptied. An
    error of the reconciliation itself, such as a failure of the database, is reported and raised.
    """

    help = (
        "Discover the platform's Kubernetes cluster: the cluster, its add-ons, node groups, nodes, volumes, "
        "load balancers, ingresses and certificates, and record them in the ledger of infrastructure resources. "
        "Read-only: nothing is created or destroyed in the cloud."
    )

    def summary(self, resource_type: str, counts: dict[str, int]) -> str:
        """
        Describe the reconciliation of one resource type.

        The counts are changes to the ledger, not to the infrastructure. ``created`` counts the resources that were
        recorded for the first time, e.g. a node that the autoscaler added, and ``destroyed`` those that no longer
        exist. For a namespaced type, the description names the namespace, because the resources of other namespaces,
        such as the load balancer of a shared ingress controller, are not counted.

        :param resource_type: The resource type, e.g. ``kubernetes.node``.
        :param counts: The counts that :func:`sync_inventory` returned for the type.
        :returns: One line of output.
        """
        namespaced = {source.resource_type for source in KUBERNETES_SOURCES if source.namespaced}
        scope = f" in namespace {smarter_settings.environment_namespace}" if resource_type in namespaced else ""
        return (
            f"{resource_type}: {counts['found']} found{scope}, {counts['created']} newly recorded, "
            f"{counts['destroyed']} no longer found"
        )

    def handle(self, *args, **options):
        """
        Reconcile the ledger with the cluster, and print a line for each resource type.

        :param args: Unused.
        :param options: Unused.
        :raises Exception: The exception of :func:`sync_inventory`, after the failure is reported.
        """
        self.handle_begin()
        try:
            results = sync_inventory()
        # pylint: disable=broad-except
        except Exception as exc:
            self.handle_completed_failure(exc, f"Failed to sync the infrastructure inventory: {exc}")
            raise
        if not results:
            self.stdout.write(self.style.WARNING("Nothing could be listed. Is the Kubernetes cluster available?"))
        for resource_type, counts in sorted(results.items()):
            self.stdout.write(self.summary(resource_type, counts))
        self.handle_completed_success()
