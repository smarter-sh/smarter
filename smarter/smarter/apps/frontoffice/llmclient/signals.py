"""
The signals of the llmclient app: the events of an LLMClient's deployment, its DNS records and its use.

They let the code that causes an event stay independent of what must follow from it. For example, saving an LLMClient as
deployed only sends :data:`llmclient_deploy`; the receiver queues the Celery task that creates the DNS record and the
ingress. The receivers in :mod:`smarter.apps.frontoffice.llmclient.receivers` handle every signal: a few queue a task,
and the others write to the log.

**What it provides**

- **State changes of an LLMClient**, which ``LLMClient.save()`` sends: :data:`llmclient_deploy`,
  :data:`llmclient_undeploy`, :data:`llmclient_deploy_status_changed` and
  :data:`llmclient_dns_verification_status_changed`.
- **Results**, which the deployment tasks send: :data:`llmclient_deployed`, :data:`llmclient_deploy_failed`,
  :data:`llmclient_dns_verification_initiated`, :data:`llmclient_dns_verified` and :data:`llmclient_dns_failed`.
  ``LLMClient.save()`` sends the last four too, when the DNS verification status changes to the matching value.
- **The start and the end of each Celery task**: the signals named ``pre_`` and ``post_``. Their sender is the task.
- **Use**: :data:`llmclient_called`, sent for each request to the chat api.
- **The manifest broker**: :data:`broker_ready`.

``LLMClient.save(asynchronous=True)``, with which the tasks save an LLMClient, sends none of these signals.

Receivers run in the process that sends the signal, so one that has slow work to do must queue a task.
"""

from django.dispatch import Signal

llmclient_called = Signal()
"""
Sent when the chat api receives an authorized request for an LLMClient.

The view sends it before Django dispatches the request to a method handler, so it is also sent for a request whose HTTP
method the view then refuses. The receiver queues the task that records the request.

**Arguments**

- ``llmclient`` (LLMClient): the LLMClient that was called.
- ``request`` (HttpRequest): the request.
- ``data`` (dict): the request's body.
- ``args`` and ``kwargs``: the view's positional and keyword arguments.
"""

llmclient_dns_verification_initiated = Signal()
"""
Sent when the verification of a domain's DNS record starts.

The deployment tasks send it before their first check, with all of the arguments. ``LLMClient.save()`` sends it when the
DNS verification status changes to ``Verifying``, with ``llmclient`` only.

**Arguments**

- ``llmclient`` (LLMClient): the LLMClient that the domain serves, or None.
- ``domain_name`` (str): the domain.
- ``record_type`` (str): the type of the DNS record, e.g. ``A``.
- ``task_id`` (str): the id of the Celery task, which identifies it in the log.
"""

llmclient_dns_verified = Signal()
"""
Sent when a domain's DNS record exists and the domain resolves.

:func:`~smarter.apps.frontoffice.llmclient.tasks.verify_domain.check_domain` sends it with all of the arguments.
``LLMClient.save()`` sends it when the DNS verification status changes to ``Verified``, with ``llmclient`` only.

**Arguments**

- ``llmclient`` (LLMClient): the LLMClient that the domain serves, or None.
- ``domain_name`` (str): the domain.
- ``record_type`` (str): the type of the DNS record, e.g. ``A``.
- ``addresses`` (set[str]): the values to which the domain resolves.
- ``task_id`` (str): the id of the Celery task.
"""

llmclient_dns_failed = Signal()
"""
Sent when a check finds that a domain does not resolve, and when its verification is abandoned.

A new DNS record takes time to propagate, so the signal can be sent many times before the domain is verified.
``LLMClient.save()`` also sends it when the DNS verification status changes to ``Failed``, with ``llmclient`` only.

**Arguments**

- ``llmclient`` (LLMClient): the LLMClient that the domain serves, or None.
- ``domain_name`` (str): the domain.
- ``record_type`` (str): the type of the DNS record, e.g. ``A``.
- ``reason`` (str): why the check failed, e.g. ``the DNS query timed out``.
- ``task_id`` (str): the id of the Celery task.
"""

llmclient_dns_verification_status_changed = Signal()
"""
Sent by ``LLMClient.save()``, before it writes to the database, when the DNS verification status has changed.

**Arguments**

- ``llmclient`` (LLMClient): the LLMClient, with its new status.
"""

llmclient_deploy = Signal()
"""
Sent by ``LLMClient.save()`` when an LLMClient becomes deployed, or is created as deployed.

The receiver queues the :func:`~smarter.apps.frontoffice.llmclient.tasks.deploy_default_api.deploy_default_api` task.
The signal is sent after the LLMClient is saved, because the task needs its id.

**Arguments**

- ``llmclient`` (LLMClient): the LLMClient to deploy.
"""


llmclient_deployed = Signal()
"""
Sent when an LLMClient is served on its default host.

:func:`~smarter.apps.frontoffice.llmclient.tasks.deploy_default_api.continue_default_api_deployment` sends it when the
TLS certificate is issued, and again when the deployment is complete, so a receiver must be idempotent. The receiver
queues the deployment on the LLMClient's custom host, if it has one.

**Arguments**

- ``llmclient`` (LLMClient): the LLMClient.
- ``task_id`` (str): the id of the Celery task that started the deployment.
"""

llmclient_deploy_failed = Signal()
"""
Sent when an LLMClient cannot be deployed.

The deployment tasks send it with every argument except ``llmclient``. ``LLMClient.save()`` sends it when the DNS
verification status changes to ``Failed``, with ``llmclient`` only.

**Arguments**

- ``llmclient`` (LLMClient): the LLMClient.
- ``llmclient_id`` (int): the LLMClient's id.
- ``with_domain_verification`` (bool): whether the deployment verifies the default host.
- ``name`` (str): the LLMClient's name, if it was found.
- ``reason`` (str): why the deployment failed.
- ``task_id`` (str): the id of the Celery task that started the deployment.
"""

llmclient_deploy_status_changed = Signal()
"""
Sent by ``LLMClient.save()``, with :data:`llmclient_dns_verification_status_changed`, for the same change.

**Arguments**

- ``llmclient`` (LLMClient): the LLMClient, with its new DNS verification status.
"""
llmclient_undeploy = Signal()
"""
Sent by ``LLMClient.save()`` when an LLMClient that was deployed no longer is.

The receiver queues the :func:`~smarter.apps.frontoffice.llmclient.tasks.undeploy_default_api.undeploy_default_api`
task.

**Arguments**

- ``llmclient`` (LLMClient): the LLMClient to undeploy.
"""

# tasks
pre_create_llmclient_request = Signal()
"""
Sent before the ``create_llmclient_request`` task records a request to an LLMClient.

**Arguments**

- ``llmclient_id`` (int): the LLMClient's id.
- ``request_data`` (dict): the request's body. It contains the user's prompt, so a receiver must not log it.
- ``task_id`` (str): the id of the Celery task.
"""

pre_verify_domain = Signal()
"""
Sent before the first check of a domain's DNS record.

**Arguments**

- ``domain_name`` (str): the domain.
- ``record_type`` (str): the type of the DNS record, e.g. ``A``.
- ``task_id`` (str): the id of the Celery task.
"""

pre_destroy_domain_A_record = Signal()
"""
Sent before the ``destroy_domain_A_record`` task deletes the A record of a host.

**Arguments**

- ``hostname`` (str): the host.
- ``api_host_domain`` (str): the domain whose DNS zone contains the record.
- ``task_id`` (str): the id of the Celery task, or None if the caller passed none.
"""

pre_deploy_default_api = Signal()
"""
Sent when the ``deploy_default_api`` task starts, before it reads the LLMClient.

**Arguments**

- ``llmclient_id`` (int): the LLMClient's id.
- ``with_domain_verification`` (bool): whether the deployment verifies the default host.
- ``task_id`` (str): the id of the Celery task.
"""

pre_undeploy_default_api = Signal()
"""
Sent when the ``undeploy_default_api`` task starts, before it reads the LLMClient.

**Arguments**

- ``llmclient_id`` (int): the LLMClient's id.
- ``task_id`` (str): the id of the Celery task.
"""

pre_delete_default_api = Signal()
"""
Sent before the ``delete_default_api`` task deletes the DNS record and the ingress of a deleted LLMClient.

**Arguments**

- ``url`` (str): the URL of the LLMClient's default host.
- ``account_number`` (str): the number of the account that owned the LLMClient.
- ``name`` (str): the LLMClient's name.
- ``task_id`` (str): the id of the Celery task.
"""

pre_deploy_custom_api = Signal()
"""
Sent before the ``deploy_custom_api`` task creates the DNS record and the ingress of a custom host.

**Arguments**

- ``llmclient_id`` (int): the LLMClient's id.
- ``name`` (str): the LLMClient's name.
- ``custom_host`` (str): the host, e.g. ``support.llmclients.example.com``.
- ``task_id`` (str): the id of the Celery task.
"""

post_create_llmclient_request = Signal()
"""
Sent after the ``create_llmclient_request`` task has recorded a request to an LLMClient.

**Arguments**

- ``llmclient_id`` (int): the LLMClient's id.
- ``request_data`` (dict): the request's body. It contains the user's prompt, so a receiver must not log it.
- ``task_id`` (str): the id of the Celery task.
"""

post_verify_domain = Signal()
"""
Sent after the last check of a domain's DNS record, whether or not the domain was verified.

**Arguments**

- ``domain_name`` (str): the domain.
- ``record_type`` (str): the type of the DNS record, e.g. ``A``.
- ``verified`` (bool): False if the domain could not be verified. The ``verify_domain`` task omits it on success.
- ``attempts`` (int): how many checks were made, if the ``verify_domain`` task gave up.
- ``task_id`` (str): the id of the Celery task.
"""

post_destroy_domain_A_record = Signal()
"""
Sent after the ``destroy_domain_A_record`` task has run, even if there was no record to delete.

**Arguments**

- ``hostname`` (str): the host, as it exists in DNS.
- ``api_host_domain`` (str): the domain whose DNS zone contained the record.
- ``task_id`` (str): the id of the Celery task, or None if the caller passed none.
"""

post_deploy_default_api = Signal()
"""
Sent when a deployment has its certificate, has failed, or has nothing to do.

The verification of the default host, if requested, continues after the certificate is issued, and a failure there sends
the signal a second time. If the platform does not create ingresses, a successful deployment does not send it, and
neither does a ``deploy_default_api`` task that does not find its LLMClient.

**Arguments**

- ``llmclient_id`` (int): the LLMClient's id.
- ``with_domain_verification`` (bool): whether the deployment verifies the default host.
- ``outcome`` (str): what happened. It is omitted for most failures, which :data:`llmclient_deploy_failed` explains.
- ``task_id`` (str): the id of the Celery task that started the deployment.
"""

post_undeploy_default_api = Signal()
"""
Sent when the ``undeploy_default_api`` task ends, whether or not it undeployed the LLMClient.

**Arguments**

- ``llmclient_id`` (int): the LLMClient's id.
- ``success`` (bool): False if the LLMClient was not found, and otherwise omitted.
- ``outcome`` (str): why nothing was undeployed, if so.
- ``task_id`` (str): the id of the Celery task.
"""

post_delete_default_api = Signal()
"""
Sent after the ``delete_default_api`` task has tried to delete the DNS record and the ingress of an LLMClient.

It does not say whether every resource was deleted, which the task logs.

**Arguments**

- ``url`` (str): the URL of the LLMClient's default host.
- ``account_number`` (str): the number of the account that owned the LLMClient.
- ``name`` (str): the LLMClient's name.
- ``task_id`` (str): the id of the Celery task.
"""

post_deploy_custom_api = Signal()
"""
Sent after the ``deploy_custom_api`` task has created the DNS record and the ingress of a custom host.

**Arguments**

- ``llmclient_id`` (int): the LLMClient's id.
- ``task_id`` (str): the id of the Celery task.
"""

broker_ready = Signal()
"""
Sent once by each LLMClient manifest broker, the first time that it is ready to process commands.

**Arguments**

- ``broker`` (AbstractBroker): the broker.
"""
