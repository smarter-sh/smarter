"""
The core apps: what every Smarter platform needs before anyone can build an AI application on it.

A university that gives its students an AI assistant needs more than an LLM. It has to know who the students are, limit
what they may spend, keep its API keys out of sight, and show afterwards who asked for what. These needs are the same
for every application, so Smarter meets them once, in the apps of this package. The back office
(:mod:`smarter.apps.backoffice`) and the front office (:mod:`smarter.apps.frontoffice`) are built on top of this core.

**What it provides**

- **People and organizations**: :mod:`~smarter.apps.core.account` has the users, the accounts that group them, their
  permissions, and the charges and budgets of what they use. An account is a generic container for users who belong
  together, such as a company, a department or a class section.
- **Manifests**: :mod:`~smarter.apps.core.manifest` is the engine that reads, validates and applies the YAML description
  of a resource. :mod:`~smarter.apps.core.identity` uses it for accounts, users and budgets.
- **Credentials**: :mod:`~smarter.apps.core.secret` stores passwords and API keys encrypted, and
  :mod:`~smarter.apps.core.drf` has the API keys with which other software signs in to Smarter.
- **Records**: :mod:`~smarter.apps.core.journal` records requests to the API and their responses, and
  :mod:`~smarter.apps.core.annotation` attaches the notes of other systems to Smarter's resources.
- **Hosting**: :mod:`~smarter.apps.core.infrastructure` is the path to DNS, certificates, Kubernetes and storage, and
  :mod:`~smarter.apps.core.customdomain` lets an account serve its LLMClients from a domain of its own.
- **The platform itself**: :mod:`~smarter.apps.core.platform` has what all apps share, such as the web console's page
  and the registry of brokers, and :mod:`~smarter.apps.core.docs` serves the reference documentation of the API and
  the manifests.

**How it works**

For example, an instructor runs ``smarter apply`` with the manifest of a Secret:

1. ``drf`` identifies the instructor by the API key in the request, and ``account`` knows to which accounts they belong.
2. ``platform`` finds the broker of the kind ``Secret``, which the ``secret`` app registered when Django started.
3. The broker, which is built on ``manifest``, validates the document, and saves the Secret with its value encrypted.
4. ``journal`` records the command and its result.

**Which app may import which**

The apps form layers, and an app imports only from its own layer and those below it:

1. ``annotation``, ``docs``, ``infrastructure``, ``journal`` and ``platform``
2. ``account``
3. ``manifest``
4. ``identity``
5. ``customdomain``, ``drf`` and ``secret``, together with the back-office and front-office apps

The order keeps the apps at the bottom usable by all others, without circular imports. When a lower app needs something
that a higher one has, the higher app registers it, in :mod:`smarter.apps.core.platform.sam.registry` or
:mod:`smarter.apps.core.platform.services`. The tests in ``smarter/tests/test_core_layering.py`` enforce the order.
Their one exception is the ``admin.py`` of a lower app, which may import the account app's admin site.
"""
