"""
Celery tasks for the customdomain app, and how everything else queues them.

Each task is a module of its own. :mod:`~smarter.apps.core.customdomain.tasks.queue` has the ``queue_*`` functions,
which are how the custom-domain broker, the management commands and other apps queue them, once the current
transaction commits (issue #1098).

Every task is queued through those functions and nothing else, so they, and not the tasks, are what this package
exports. Celery registers each task when it imports the package (``autodiscover_tasks``), which imports every
task's module. Anything else is imported from its own module, e.g. a task that a management command runs
synchronously with ``--foreground``.
"""

from .queue import (
    queue_create_custom_domain_dns_record,
    queue_delete_cluster_issuer,
    queue_register_custom_domain,
    queue_verify_custom_domain,
)

__all__ = [
    "queue_create_custom_domain_dns_record",
    "queue_delete_cluster_issuer",
    "queue_register_custom_domain",
    "queue_verify_custom_domain",
]
