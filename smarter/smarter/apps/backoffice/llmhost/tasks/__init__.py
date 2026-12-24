"""
Celery tasks for the llmhost app, and how the web server queues them.

- :mod:`~smarter.apps.backoffice.llmhost.tasks.llmhost`: launch, destroy and delete an LLMHost, and check its status.
- :mod:`~smarter.apps.backoffice.llmhost.tasks.compute`: reconcile LLMHostComputes' node groups, delete a deleted
  compute's node group, and charge for their nodes.
- :mod:`~smarter.apps.backoffice.llmhost.tasks.dns`: the DNS records of LLMHosts' Ingresses.
- :mod:`~smarter.apps.backoffice.llmhost.tasks.queue`: the ``queue_*`` functions, which are how the manifest brokers, the
  api, the admin and the receivers change LLMHosts and computes. Only the infrastructure worker writes to the
  cluster and the cloud (ADR-038, phase 3, issue #1080).

The package exports the ``queue_*`` functions, never a task, so that nothing outside
:mod:`~smarter.apps.backoffice.llmhost.tasks.queue` queues one (ADR-030, rule 10). Importing ``queue`` imports both task
modules, so Celery registers every task, Celery Beat's included. Anything else, a task that a test runs, or a helper such as
:func:`~smarter.apps.backoffice.llmhost.tasks.dns.create_dns_record`, is imported from its own module. Each task names itself
``smarter.apps.backoffice.llmhost.tasks.<function>`` (:data:`~smarter.apps.backoffice.llmhost.const.TASK_NAME_PREFIX`), whatever its
module, which is the name that Celery Beat's schedule uses.
"""

from .queue import (
    queue_delete,
    queue_destroy,
    queue_launch,
    queue_nodegroup_deletion,
    queue_reconcile,
    queue_reconcile_compute_later,
)

__all__ = [
    "queue_delete",
    "queue_destroy",
    "queue_launch",
    "queue_nodegroup_deletion",
    "queue_reconcile",
    "queue_reconcile_compute_later",
]
