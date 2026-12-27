"""
Celery tasks: the slow work of a custom domain, which depends on the cloud provider, public DNS and Kubernetes.

Registering a domain creates a DNS zone, verifying it can take a day, and deleting it removes a ClusterIssuer from the
cluster. None of this can happen during a web request, so each step is a Celery task, in a module of its own:

- :mod:`~smarter.apps.core.customdomain.tasks.register_custom_domain` creates the domain's DNS zone.
- :mod:`~smarter.apps.core.customdomain.tasks.verify_custom_domain` checks the delegation, and creates the
  ClusterIssuer.
- :mod:`~smarter.apps.core.customdomain.tasks.create_custom_domain_dns_record` creates a DNS record in the zone.
- :mod:`~smarter.apps.core.customdomain.tasks.delete_cluster_issuer` deletes the ClusterIssuer of a deleted domain.

**How to start a task**

The package exports only the ``queue_*`` functions of :mod:`~smarter.apps.core.customdomain.tasks.queue`, and not the
tasks, because every other module must queue a task through them (issue #1098). They queue the task when the current
transaction commits.

Celery registers the tasks when ``autodiscover_tasks`` imports the package, which imports the module of each task.
Code that runs a task synchronously, such as ``manage.py verify_custom_domain --foreground``, imports it from its own
module.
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
