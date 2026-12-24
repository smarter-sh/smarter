Smarter Custom Domain
=====================

Overview
--------

A Smarter **CustomDomain** serves :doc:`LLMClients <smarter-llmclient>` and
:doc:`Proxies <smarter-proxy>` from a domain name of your own, such as
``customer-service-bot.example.com`` or ``openai.llm.example.com``, rather than from the platform's
default domain. Like every
other Smarter resource, a CustomDomain is declared in a manifest, is owned by the user who applies
it, and is shared with the user's account.

Smarter hosts a CustomDomain in an AWS Route53 hosted zone. Once you add the hosted zone's NS
records to your root domain's DNS settings, Smarter verifies the domain, and the LLMClients and
Proxies that use it are reachable at ``https://<name>.<domain-name>``, each with a TLS certificate of
its own. One LLMClient and any number of Proxies may use a domain, as long as no two of them make the
same host.

How It Works
------------

A CustomDomain is managed with the ``smarter`` CLI, and in the web console's Custom Domains page:

.. code-block:: console

    smarter apply -f custom-domain.yaml
    smarter deploy customdomain example_custom_domain
    smarter describe customdomain example_custom_domain
    smarter get customdomains
    smarter delete customdomain example_custom_domain

Setting one up takes three steps of yours, and Smarter does the rest:

.. figure:: /_static/custom-domain-setup.svg
   :alt: A timeline of seven steps, yours on the left and Smarter's on the right. 1, you apply and deploy the
         CustomDomain. 2, Smarter creates its DNS zone. 3, you add the NS records to your root domain's DNS settings.
         4, Smarter checks the domain every 30 minutes, for up to 24 hours. 5, Smarter verifies it, and emails you. 6,
         you give the domain to a Proxy or an LLMClient, before or after it is verified. 7, Smarter serves it over
         https, with a certificate of its own. A domain that isn't verified after 24 hours is Failed: correct the NS
         records, and deploy it again.
   :width: 100%

   Who does what to set up a custom domain.

- ``apply`` creates, or updates, the CustomDomain. Its ``domainName`` can be changed until the
  domain is registered.
- ``deploy`` registers the domain with AWS: Smarter creates its Route53 hosted zone, in the
  background. ``describe`` then reports the hosted zone, and the DNS records to
  add to your root domain's DNS settings, in ``status``.
- ``delete`` deletes the Smarter resource and its certificate issuer, but not its Route53 hosted zone. A CustomDomain that an
  LLMClient or a Proxy uses cannot be deleted: deleting it would delete the LLMClient, and take the
  Proxy's custom host away.

The web console's Custom Domains page lists your own CustomDomains, and those shared with you, and
clones, renames and deletes them.

The Manifest
------------

.. code-block:: yaml

    apiVersion: smarter.sh/v1
    kind: CustomDomain
    metadata:
      name: example_custom_domain
      description: Serves the company's LLMClients from llmclients.example.com.
      version: 1.0.0
    spec:
      config:
        domainName: llmclients.example.com

``status`` is read only. Besides the owner, it reports ``awsHostedZoneId``, ``dnsRecords``, the
verification fields below, and, in ``dependencies``, the LLMClient that uses the CustomDomain.

Verification
------------

After ``deploy``, Smarter checks the domain every 30 minutes, for up to 24 hours, and emails the
account's contacts the result. If it failed, correct the NS records, and ``deploy`` it again to restart the checks. ``status.verificationStatus`` is ``Not Verified``, ``Verifying``, ``Verified`` or
``Failed``, and the web console's Custom Domains page shows it as a badge. A CustomDomain is
**Verified**, at ``status.verifiedAt``, when:

1. its NS records are delegated to its Route53 hosted zone, i.e. your root domain's DNS settings
   include the NS records that ``describe`` reports, and
2. its certificate issuer is ready. Once the domain is delegated, Smarter creates a cert-manager
   ClusterIssuer for it, which answers Let's Encrypt's DNS-01 challenges in the domain's own hosted
   zone. (The platform's own ClusterIssuer can only answer them in the platform's zone.)

While it is not verified, ``status.verificationMessage`` says which step is not complete, and why.
https itself is served by each LLMClient that uses the domain, on its own subdomain,
``<llmclient>.<domain>``, with its own ingress, and its own certificate, which the domain's issuer
issues: one certificate per host, never a wildcard. The LLMClient's deployment manages both.

The ClusterIssuer is named after the environment's namespace and the domain, e.g.
``smarter-platform-prod-llmclients.example.com``, so that two environments in one cluster never share
one. A platform without cert-manager sets ``SMARTER_APP_CUSTOMDOMAIN_TASKS_CREATE_CLUSTER_ISSUER`` to
false: its custom domains are then verified once they are delegated. The infrastructure worker's
ClusterRole lets it create and delete ClusterIssuers.

Serving on a Custom Domain
--------------------------

Custom domains are a Django app of their own, ``smarter.apps.core.customdomain``, which knows nothing about the
resources that serve on a domain. A resource that does, e.g. a Proxy with its ``spec.customDomain``, refers
to the CustomDomain, and listens for the ``custom_domain_verified`` signal, which the verification sends once the
domain is verified, to deploy itself on it. The CustomDomain broker's ``dependents`` lists those resources, so
that a CustomDomain that one of them uses is never deleted. The app, its web console pages and its manifest are
on while ``SMARTER_APP_CUSTOMDOMAIN_ENABLE`` is true, the default.

Django refuses a request whose host is not in its ``ALLOWED_HOSTS``, before any of Smarter's own
middleware sees it. ``ALLOWED_HOSTS`` is therefore
:class:`~smarter.apps.core.customdomain.allowed_hosts.SmarterAllowedHosts`: the platform's own hosts, plus
every host under a verified custom domain. Smarter's security middleware then accepts only the hosts
that a resource answers, e.g. a Proxy's custom host, and refuses the rest with a 400.

Usage Reports
-------------

A Custom Domain reports the usage of the LLMClients and Proxies that are served on it, added up: their requests,
LLM calls, tokens and cost over time, by user, API key, model, Provider and resource. Its history lists their
requests one by one, newest first, and the summary lists every domain that the user may read. See :doc:`/smarter-platform/system-administration/costs-and-auditing/usage-reports`.

Technical Reference
-------------------

.. toctree::
   :maxdepth: 1

   customdomain/admin
   customdomain/allowed-hosts
   customdomain/cluster-issuer
   customdomain/const
   customdomain/exceptions
   customdomain/management-commands
   customdomain/manifest
   customdomain/models
   customdomain/receivers
   customdomain/reports
   customdomain/serializers
   customdomain/signals
   customdomain/tasks
   customdomain/urls
   customdomain/views
