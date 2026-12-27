"""
Identity: manifests for accounts, users and budgets, i.e. for who uses the platform, and how much they may spend.

Someone who sets up Smarter for a university has to enter its departments, its courses, hundreds of people, and a
spending limit for each of them. This can be done page by page in the web console. It can also be written down once, as
manifests in YAML files, which can be reviewed, kept in a Git repository, and applied again to a second platform. This
app makes that possible, for three kinds of resource.

**What it provides**

- **Account**: a group of users who belong together, such as a company, a department or a class section. Broker:
  :mod:`~smarter.apps.core.identity.manifest.brokers.account`.
- **User**: a person who signs in, and the accounts to which they belong. Broker:
  :mod:`~smarter.apps.core.identity.manifest.brokers.user`.
- **Budget**: a spending limit, and the people and resources to which it applies. Broker:
  :mod:`~smarter.apps.core.identity.manifest.brokers.budget`.

Each kind has Pydantic models in ``manifest/models/``, which define what its manifest may contain, and a broker, which
carries out commands such as ``smarter apply`` and ``smarter describe``.
:class:`~smarter.apps.core.identity.apps.IdentityConfig` registers the brokers. The app has no Django models: the
accounts, users and budgets themselves are those of :mod:`smarter.apps.core.account`.

**How it works**

For example, an administrator applies the manifest of a new course, ``biology_101``:

1. The ``smarter`` command sends the manifest to the API, which finds the broker of the kind ``Account`` in
   :mod:`smarter.apps.core.platform.sam.registry`.
2. The broker validates the manifest with :class:`~smarter.apps.core.identity.manifest.models.account.model.SAMAccount`.
3. The broker's ``apply()`` checks that the administrator is a superuser, copies the manifest's values onto an
   ``Account``, and saves it.
4. The administrator applies a User manifest for each student, whose ``spec.accounts`` contains the number of the
   course's account, and a Budget manifest that lists the students.

**Why it is an app of its own**

The brokers are built on the manifest engine, :mod:`smarter.apps.core.manifest`, which is itself built on the account
app. If the account app contained them, the two would import each other.
"""
