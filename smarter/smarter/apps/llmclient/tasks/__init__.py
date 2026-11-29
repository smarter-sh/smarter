"""
Celery tasks for the llmclient app, and how everything else queues them.

Each task is a module of its own. :mod:`~smarter.apps.llmclient.tasks.queue` has the ``queue_*`` functions, which
are how the receivers, the custom-domain broker, the REST api and the management commands queue them, once the
current transaction commits (issue #1098).

Every task is queued through those functions and nothing else, so they, and not the tasks, are what this
package exports. Celery registers each task when it imports the package (``autodiscover_tasks``), which imports
every task's module. Code that runs a task synchronously, e.g. a management command's ``--foreground``, or a
test, imports the task from its own module, e.g. ``smarter.apps.llmclient.tasks.undeploy_default_api``.
"""

# Celery registers a task when its module is imported. queue imports the module of every task that is queued.
# The one task that nothing queues is imported here: Celery Beat runs it.
from . import delete_orphan_dns_records  # noqa: F401
from .exceptions import (
    LLMClientCustomDomainExists,
    LLMClientCustomDomainNotFound,
    LLMClientTaskError,
)
from .queue import (
    queue_continue_default_api_deployment,
    queue_create_custom_domain_dns_record,
    queue_delete_default_api,
    queue_deploy_custom_api,
    queue_deploy_default_api,
    queue_destroy_domain_A_record,
    queue_llmclient_request,
    queue_register_custom_domain,
    queue_undeploy_default_api,
    queue_verify_custom_domain,
    queue_verify_domain,
)
from .utils import is_taskable

__all__ = [
    "queue_continue_default_api_deployment",
    "queue_create_custom_domain_dns_record",
    "queue_delete_default_api",
    "queue_deploy_custom_api",
    "queue_deploy_default_api",
    "queue_destroy_domain_A_record",
    "queue_llmclient_request",
    "queue_register_custom_domain",
    "queue_undeploy_default_api",
    "queue_verify_custom_domain",
    "queue_verify_domain",
    "LLMClientCustomDomainExists",
    "LLMClientCustomDomainNotFound",
    "LLMClientTaskError",
    "is_taskable",
]
