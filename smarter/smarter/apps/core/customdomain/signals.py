"""
Signals: the events in the life of a custom domain, which other apps can react to.

Verifying a domain can take a day, and nobody waits for it at a screen. When it succeeds, the applications that use
the domain must start to answer on it without further action by the user. The customdomain app doesn't know which
applications those are. It announces each event with a Django signal, and the apps that depend on the domain connect a
receiver.

**What it provides**

- **Registration**: :data:`pre_register_custom_domain` and :data:`post_register_custom_domain`, sent by the task that
  creates the domain's DNS zone.
- **DNS records**: :data:`pre_create_custom_domain_dns_record` and :data:`post_create_custom_domain_dns_record`.
- **Verification**: :data:`pre_verify_custom_domain` and :data:`post_verify_custom_domain`, sent before the first
  check and after the last.
- **Results of verification**: :data:`custom_domain_verified`, to which the LLMClient and Proxy apps respond by
  deploying their resources on the domain, and :data:`custom_domain_verification_status_changed`, to which they
  respond by invalidating what they cached about it.
- **The manifest broker**: :data:`broker_ready`.

**How it works**

For example, the last missing NS record of ``llm.example.com`` takes effect, and the Proxy ``openai`` uses the domain:

1. The verification task finds the domain ready, and saves its status, which sends
   :data:`custom_domain_verification_status_changed`. The console's lists show the domain as Verified the next time
   that they are loaded.
2. The task sends :data:`custom_domain_verified`. The Proxy app's receiver finds ``openai``, and queues the task that
   deploys it at ``openai.llm.example.com``.
3. The task sends :data:`post_verify_custom_domain`, which this app logs.

**Rules**

- Receivers run in the process that sends the signal, usually a Celery worker. One that has slow work to do must queue
  a task, as the receivers of :data:`custom_domain_verified` do.
- The tasks in :mod:`smarter.apps.core.customdomain.tasks` also pass their ``task_id`` with the signals that are named
  ``pre_`` or ``post_``. :mod:`smarter.apps.core.customdomain.receivers` logs the signals.
"""

from django.dispatch import Signal

pre_register_custom_domain = Signal()
"""
Sent when Smarter starts to register a custom domain, before it creates the domain's DNS zone.

The :func:`~smarter.apps.core.customdomain.tasks.register_custom_domain.register_custom_domain` task, which is the
sender, sends it each time it runs. It has not yet checked whether the domain can be registered, so the registration
may still fail, or prove unnecessary.

**Arguments**

- ``account_id`` (int): the id of the account that registers the domain.
- ``domain_name`` (str): the domain, e.g. ``example.com``.
- ``task_id`` (str): the id of the Celery task, which identifies it in the log.
"""

pre_create_custom_domain_dns_record = Signal()
"""
Sent before Smarter creates a DNS record in a custom domain's zone.

The :func:`~smarter.apps.core.customdomain.tasks.create_custom_domain_dns_record.create_custom_domain_dns_record`
task, which is the sender, sends it each time it runs. The task runs again if the new record has not appeared in the
zone yet, so one record can cause several of these signals, followed by one
:data:`post_create_custom_domain_dns_record`.

**Arguments**

- ``custom_domain_id`` (int): the id of the CustomDomain.
- ``record_name`` (str): the name of the record, e.g. ``_acme-challenge.example.com``.
- ``record_type`` (str): the type of the record, e.g. ``CNAME`` or ``TXT``.
- ``record_value`` (str): the value of the record.
- ``record_ttl`` (int): the time, in seconds, for which resolvers may cache the record.
- ``task_id`` (str): the id of the Celery task, which identifies it in the log.
"""
pre_verify_custom_domain = Signal()
"""
Sent when Smarter starts to verify a custom domain, before the first check.

The :func:`~smarter.apps.core.customdomain.tasks.verify_custom_domain.verify_custom_domain` task, which is the sender,
checks a domain many times, but does not send the signal again for the later checks. :data:`post_verify_custom_domain`
announces the result, which can be a day later.

**Arguments**

- ``hosted_zone_id`` (str): the id of the domain's DNS zone.
- ``domain_name`` (str): the domain, e.g. ``example.com``.
- ``task_id`` (str): the id of the first check's Celery task, which identifies the verification in the log.
"""

post_register_custom_domain = Signal()
"""
Sent when a custom domain is registered, i.e. when it has a DNS zone.

The :func:`~smarter.apps.core.customdomain.tasks.register_custom_domain.register_custom_domain` task sends it, and is
the sender. It is also sent if the domain was already registered, in which case no zone was created. A newly
registered domain cannot serve anything until it is verified, which :data:`custom_domain_verified` announces.

**Arguments**

- ``account_id`` (int): the id of the account that registered the domain.
- ``domain_name`` (str): the domain, e.g. ``example.com``.
- ``task_id`` (str): the id of the Celery task, which identifies it in the log.
- ``outcome`` (str): a sentence for the log. It is sent only if the domain was already registered.
"""
post_create_custom_domain_dns_record = Signal()
"""
Sent when a DNS record exists in a custom domain's zone, and Smarter has saved its own copy of it.

The :func:`~smarter.apps.core.customdomain.tasks.create_custom_domain_dns_record.create_custom_domain_dns_record` task
sends it, and is the sender. By then, the record is a :class:`~smarter.apps.core.customdomain.models.CustomDomainDNS`
row. It is also sent if the zone already had the record.

**Arguments**

- ``custom_domain_id`` (int): the id of the CustomDomain.
- ``record_name`` (str): the name of the record, e.g. ``_acme-challenge.example.com``.
- ``record_type`` (str): the type of the record, e.g. ``CNAME`` or ``TXT``.
- ``record_value`` (str): the value of the record.
- ``record_ttl`` (int): the time, in seconds, for which resolvers may cache the record.
- ``task_id`` (str): the id of the Celery task, which identifies it in the log.
"""
post_verify_custom_domain = Signal()
"""
Sent when the verification of a custom domain ends, whether it succeeded or failed.

The :func:`~smarter.apps.core.customdomain.tasks.verify_custom_domain.verify_custom_domain` task sends it, and is the
sender. It does not send it for a domain that has no DNS zone, which fails before the first check. The app's receivers
log the signal. A receiver that acts on a successful verification should connect to :data:`custom_domain_verified`
instead.

**Arguments**

- ``hosted_zone_id`` (str): the id of the domain's DNS zone.
- ``domain_name`` (str): the domain, e.g. ``example.com``.
- ``verified`` (bool): True if the domain is verified. False if it was still not verified at the last check.
- ``blocker`` (str): the step that is incomplete. It is sent only if ``verified`` is False.
- ``task_id`` (str): the id of the first check's Celery task, which identifies the verification in the log.
"""


custom_domain_verification_status_changed = Signal()
"""
Sent when Smarter saves a custom domain's verification status, for the caches that depend on it.

The sender is the CustomDomain class, whose method
:meth:`~smarter.apps.core.customdomain.models.CustomDomain.set_verification_status` sends it, because the method saves
the status with ``update()``, which sends no ``post_save``. It sends the signal each time it is called, even if the
status is the same as before.

This app and the LLMClient app respond by invalidating the cached pages of their lists, which show the status. The
Proxy app forgets which Proxy each host on the domain belongs to.

**Arguments**

- ``custom_domain_id`` (int): the id of the CustomDomain.
- ``verification_status`` (str): its status, one of ``CustomDomain.VerificationStatusChoices``.
"""

custom_domain_verified = Signal()
"""
Sent when a custom domain is verified, so that the resources that use it can be served on it.

A domain is verified when its NS records are delegated to its DNS zone, and its certificate issuer, a cert-manager
ClusterIssuer, is Ready. The :func:`~smarter.apps.core.customdomain.tasks.verify_custom_domain.verify_custom_domain`
task then sends the signal, and is the sender. It sends it again if a verified domain is verified again, so a receiver
must be able to run more than once for a domain.

The customdomain app does not know which resources use a domain. The LLMClient and Proxy apps connect a receiver,
which finds their resources that refer to the domain, and deploys them on it. An app with a new kind of resource that
serves on custom domains does the same.

**Arguments**

- ``custom_domain_id`` (int): the id of the CustomDomain.

**Example**

.. code-block:: python

    @receiver(custom_domain_verified, dispatch_uid=__name__ + ".serve_proxies_on_verified_domain")
    def serve_proxies_on_verified_domain(sender, custom_domain_id: int, **kwargs):
        for proxy in Proxy.objects.filter(custom_domain_id=custom_domain_id):
            queue_deploy_custom_host(proxy)
"""

broker_ready = Signal()
"""
Sent when a CustomDomain broker has what it needs to carry out a command.

The sender is the class :class:`~smarter.apps.core.customdomain.manifest.brokers.custom_domain.SAMCustomDomainBroker`.
The broker sends the signal from its ``ready`` property, at most once, although the property is read many times during
a command. The app's receiver logs it.

**Arguments**

- ``broker`` (SAMCustomDomainBroker): the broker that is ready.
"""
