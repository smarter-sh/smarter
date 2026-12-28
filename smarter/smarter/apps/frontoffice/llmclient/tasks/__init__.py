"""
The Celery tasks of the llmclient app, and the functions that queue them.

Deploying an LLMClient changes DNS records and a Kubernetes cluster, and a new record or certificate can take hours to
become usable. The tasks do this work in the background, so that no web request waits for it. Each task is a module of
its own.

- **Default host**: :mod:`~smarter.apps.frontoffice.llmclient.tasks.deploy_default_api`,
  :mod:`~smarter.apps.frontoffice.llmclient.tasks.undeploy_default_api` and
  :mod:`~smarter.apps.frontoffice.llmclient.tasks.delete_default_api` create and delete what serves an LLMClient at
  ``<llmclient>.<account number>.<api domain>``.
- **Custom host**: :mod:`~smarter.apps.frontoffice.llmclient.tasks.deploy_custom_api` serves it on a custom domain too,
  and :mod:`~smarter.apps.frontoffice.llmclient.tasks.delete_custom_api` stops serving it there.
- **DNS records**: :mod:`~smarter.apps.frontoffice.llmclient.tasks.destroy_domain_a_record` and
  :mod:`~smarter.apps.frontoffice.llmclient.tasks.delete_orphan_dns_records`.
- **Use**: :mod:`~smarter.apps.frontoffice.llmclient.tasks.create_llmclient_request` records the requests to LLMClients.
- **Queueing**: :mod:`~smarter.apps.frontoffice.llmclient.tasks.queue`.

The package exports only the ``queue_*`` functions, with which the receivers, the REST api and the management commands
queue the tasks. They queue a task once the current transaction commits. Import anything else from its own module, such
as a task that a management command runs synchronously, or
:func:`~smarter.apps.frontoffice.llmclient.tasks.utils.apply_ingress_manifest`.

Celery's ``autodiscover_tasks`` imports the package, which imports the module of every task and so registers it.
"""

# Celery registers a task when its module is imported. The queue module imports every task that it queues, and this
# line imports the task that Celery Beat runs.
from . import delete_orphan_dns_records  # noqa: F401
from .queue import (
    queue_continue_default_api_deployment,
    queue_delete_custom_api,
    queue_delete_default_api,
    queue_deploy_custom_api,
    queue_deploy_default_api,
    queue_destroy_domain_A_record,
    queue_llmclient_request,
    queue_undeploy_default_api,
)

__all__ = [
    "queue_continue_default_api_deployment",
    "queue_delete_custom_api",
    "queue_delete_default_api",
    "queue_deploy_custom_api",
    "queue_deploy_default_api",
    "queue_destroy_domain_A_record",
    "queue_llmclient_request",
    "queue_undeploy_default_api",
]
