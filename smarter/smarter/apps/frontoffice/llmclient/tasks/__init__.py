"""
Celery tasks for the llmclient app, and how everything else queues them.

Each task is a module of its own. :mod:`~smarter.apps.frontoffice.llmclient.tasks.queue` has the ``queue_*`` functions, which
are how the receivers, the REST api and the management commands queue them, once the
current transaction commits (issue #1098).

Every task is queued through those functions and nothing else, so they, and not the tasks, are what this
package exports. Celery registers each task when it imports the package (``autodiscover_tasks``), which imports
every task's module. Anything else is imported from its own module: a task that code runs synchronously, e.g. a
management command's ``--foreground``, or a test, e.g. ``smarter.apps.frontoffice.llmclient.tasks.undeploy_default_api``, and
the helpers, e.g. :mod:`~smarter.apps.frontoffice.llmclient.tasks.exceptions` and
:func:`~smarter.apps.frontoffice.llmclient.tasks.utils.apply_ingress_manifest`.
"""

# Celery registers a task when its module is imported. queue imports the module of every task that is queued.
# The one task that nothing queues is imported here: Celery Beat runs it.
from . import delete_orphan_dns_records  # noqa: F401
from .queue import (
    queue_continue_default_api_deployment,
    queue_delete_default_api,
    queue_deploy_custom_api,
    queue_deploy_default_api,
    queue_destroy_domain_A_record,
    queue_llmclient_request,
    queue_undeploy_default_api,
    queue_verify_domain,
)

__all__ = [
    "queue_continue_default_api_deployment",
    "queue_delete_default_api",
    "queue_deploy_custom_api",
    "queue_deploy_default_api",
    "queue_destroy_domain_A_record",
    "queue_llmclient_request",
    "queue_undeploy_default_api",
    "queue_verify_domain",
]
