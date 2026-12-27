"""
Smarter's infrastructure layer: the platform's only path to DNS, certificates, Kubernetes, storage and messaging.

Smarter runs on infrastructure that costs money and that differs from cloud to cloud. When a customer registers a
domain, a DNS zone must be created. When a chatbot is deployed, it needs an address and a certificate. When a user
requests their data, the archive must be stored where nobody else can read it. This app defines one service for each
kind of infrastructure, and the rest of the platform calls the services instead of a cloud provider's SDK. A new cloud
therefore needs a new implementation of the services, and no change to the platform.

**What it provides**

- **The services**: :mod:`smarter.apps.core.infrastructure.services` contains the ``infrastructure`` object, whose
  properties, such as ``infrastructure.dns`` and ``infrastructure.email``, return the services.
- **The cloud providers**: :mod:`smarter.apps.core.infrastructure.providers` contains one package or module for each,
  such as ``aws``, which implements the services that depend on a cloud: DNS, certificates, private storage and other
  organizations' storage. The other services, Kubernetes (kubectl), email (SMTP), Slack and logs (Loki), do not depend
  on a cloud, and are implemented once. On AWS, email can also be sent with Simple Email Service.
- **The ledger**: :class:`~smarter.apps.core.infrastructure.models.InfrastructureResource` records the resources that
  exist, and those that existed, so that an operator can audit what the platform has provisioned and what is billed.
- **The startup checks**: :mod:`smarter.apps.core.infrastructure.startup` verifies a server's dependencies when the
  server starts.

**How it works**

For example, a Celery task registers the custom domain ``example.com``:

1. The task calls ``infrastructure.dns.get_or_create_zone("example.com")``.
2. The service sends the ``billable_resource_creating`` signal, creates the zone in the cloud, and sends
   ``billable_resource_created`` (:mod:`smarter.apps.core.infrastructure.signals`).
3. :mod:`smarter.apps.core.infrastructure.receivers` logs both signals, and records the zone in the ledger.
4. Every 15 minutes, :mod:`smarter.apps.core.infrastructure.tasks` compares the ledger with the Kubernetes cluster, and
   records the resources that were created or removed by something other than the platform.

**What it does not do**

- **It does not decide when infrastructure is needed.** The apps that call it do, e.g.
  :mod:`smarter.apps.core.customdomain` for the domains of customers and :mod:`smarter.apps.backoffice.llmhost` for
  self-hosted LLMs.
- **It does not create the platform's own infrastructure**, such as the Kubernetes cluster and the private bucket. An
  operator creates those in advance, normally with the Terraform code of the ``smarter-infrastructure`` repository.

**Safety**

The credentials in Smarter's containers are real. A service that would reach real infrastructure refuses to do so in the
unit tests, unless a test explicitly allows it.
"""
