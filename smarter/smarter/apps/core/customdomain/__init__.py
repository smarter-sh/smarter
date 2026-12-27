"""
Custom domains: an organization's own internet domain, on which Smarter serves its applications.

An application on Smarter normally has an address on the platform's domain. Most organizations want their customers,
employees or students to see a name that they know. A company's help desk should answer at ``support.example.com``, and
a university's students should call an LLM at ``openai.ai.example.edu``. This app lets the organization use a domain
that it already owns, and takes care of the DNS records and the TLS certificates.

**What it provides**

- **The models**: :class:`~smarter.apps.core.customdomain.models.CustomDomain` is a domain, with its owner and the
  progress of its verification. :class:`~smarter.apps.core.customdomain.models.CustomDomainDNS` is a copy of one of its
  DNS records. See :mod:`~smarter.apps.core.customdomain.models`.
- **The manifest**: :mod:`~smarter.apps.core.customdomain.manifest` defines the kind ``CustomDomain``, and carries out
  commands such as ``smarter apply`` and ``smarter deploy``.
- **The work**: :mod:`~smarter.apps.core.customdomain.tasks` registers and verifies domains in Celery, and
  :mod:`~smarter.apps.core.customdomain.cluster_issuer` prepares the certificates.
- **The events**: :mod:`~smarter.apps.core.customdomain.signals` tells other apps that a domain is ready, and
  :mod:`~smarter.apps.core.customdomain.receivers` cleans up after a change.
- **Accepting requests**: :mod:`~smarter.apps.core.customdomain.allowed_hosts` makes Django accept requests to the hosts
  of verified domains.
- **For people**: :mod:`~smarter.apps.core.customdomain.views` has the pages of the web console,
  :mod:`~smarter.apps.core.customdomain.api` their API, and :mod:`~smarter.apps.core.customdomain.reports` the usage
  reports. :mod:`~smarter.apps.core.customdomain.admin` and
  :mod:`~smarter.apps.core.customdomain.management.commands` are for the operators who support them.

**How it works**

For example, a company wants its LLMClient ``support`` to answer at ``support.example.com``:

1. A user writes a CustomDomain manifest for ``example.com``, and runs ``smarter apply``. Smarter saves the domain, and
   changes nothing in DNS.
2. The user runs ``smarter deploy``. A Celery task creates a DNS zone for the domain, such as an AWS Route53 hosted
   zone.
3. The company copies the zone's name servers into the domain's NS records, at the registrar where it bought the domain.
   Only somebody who controls the domain can do this, so it also proves that the domain is theirs.
4. Smarter checks periodically, by default every 30 minutes for a day. When it finds the NS records, it creates a
   certificate issuer for the domain in the Kubernetes cluster. When that is ready, the domain is Verified, and the
   account receives an email.
5. The signal :data:`~smarter.apps.core.customdomain.signals.custom_domain_verified` is sent. The LLMClient app, which
   receives it, deploys ``support`` at ``support.example.com``, if the LLMClient uses the domain.

If the company needs longer than a day, the domain becomes Failed. ``smarter deploy`` starts the checks again.

**What it doesn't do**

- It doesn't sell or transfer domains. The organization buys its domain elsewhere, and keeps it.
- It doesn't serve the applications. The host, the ingress and the certificate of each one are created when the
  resource is deployed, by :mod:`smarter.apps.frontoffice.llmclient` or :mod:`smarter.apps.backoffice.proxy`.
- It doesn't call the cloud provider directly. The DNS service is in
  :mod:`smarter.apps.core.infrastructure.services`.

A platform that can't offer custom domains turns the app off, with the environment variable
``SMARTER_APP_CUSTOMDOMAIN_ENABLE``. See :mod:`~smarter.apps.core.customdomain.apps`.
"""
