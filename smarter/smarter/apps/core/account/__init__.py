"""
Accounts: who uses Smarter, to which groups they belong, what belongs to them, and what they spend.

An account is a generic container for users who belong together. Smarter gives it no meaning of its own. It can stand
for a company, a functional area such as Finance, a class section, a project team, or any other organizational unit.
Users are associated with an account through a :class:`~smarter.apps.core.account.models.UserProfile`, and one user can
have a profile in each of several accounts. Permissions, billing and reports are all organized by account.

Nearly everything else in Smarter has an owner, which is a UserProfile, so almost every other app depends on this one.

**What it provides**

Accounts and their people:

- :mod:`~smarter.apps.core.account.models` contains the Django models. Start with
  :class:`~smarter.apps.core.account.models.Account`, :class:`~smarter.apps.core.account.models.UserProfile` and
  :class:`~smarter.apps.core.account.models.MetaDataWithOwnershipModel`, the base class of the resources that a user
  owns.
- :mod:`~smarter.apps.core.account.membership` adds users to accounts, and removes them.
- :mod:`~smarter.apps.core.account.hierarchy` arranges accounts in a tree, such as a company above its departments, and
  decides which resources they share.

Access:

- :mod:`~smarter.apps.core.account.auth` signs people in and up, and resets passwords.
- :mod:`~smarter.apps.core.account.session` remembers the profile and the language that a user has chosen, and
  :mod:`~smarter.apps.core.account.middleware` applies them to each request.
- :mod:`~smarter.apps.core.account.mixins` gives views, brokers and helpers the user, the account and the profile of a
  request.

Spending:

- :mod:`~smarter.apps.core.account.billing` records what the calls to LLM providers cost.
- :mod:`~smarter.apps.core.account.models.budget` defines budgets, and enforces them.
- :mod:`~smarter.apps.core.account.reports` reports who and what used the platform, and at what cost. Its engine builds
  the usage reports of other apps' resources too.

Ways in:

- :mod:`~smarter.apps.core.account.views` has the pages of the web console, and :mod:`~smarter.apps.core.account.api`
  the REST API and the web console's own API.
- :mod:`~smarter.apps.core.account.management.commands` has the ``manage.py`` commands, and
  :mod:`~smarter.apps.core.account.admin` the Django admin pages.
- :mod:`~smarter.apps.core.account.data_export` gives users a copy of everything that they own.

Behind them, :mod:`~smarter.apps.core.account.tasks` runs the slow work in Celery,
:mod:`~smarter.apps.core.account.receivers` reacts to changes, and :mod:`~smarter.apps.core.account.caching` keeps the
lookups that nearly every request needs.

**How it works**

For example, a university starts a course, Biology 101:

1. An administrator creates an account for it on the Add New Account page, under the account of the biology department.
   The account can then use what the department shares, such as a connection to a database.
2. The administrator adds the 30 students on the Add New User page, from a CSV file. Each student gets a ``User``, and a
   UserProfile in the course's account. Ana already studies in another course, so she keeps her ``User``, and gets a
   second profile.
3. Ana signs in, selects the course with **Change Profile**, and creates an LLMClient. It belongs to her profile in
   Biology 101, and doesn't appear among her resources in the other course.
4. She tries it in the workbench. The tokens of each response are charged to the resources that answered, such as the
   LLMClient and its Provider, to Ana, and to the account of the course.
5. A budget allows Ana $10 per month, and blocks her when it is spent. Each new charge is compared with it. Once she
   reaches the limit, her next prompt is refused, while the other students continue to work.
6. The course's account administrator opens the Reports page, and sees what each student has used and spent.

**What it doesn't do**

- The manifests of accounts, users and budgets, for ``smarter apply``, are in :mod:`smarter.apps.core.identity`. They
  are built on the manifest engine, which is built on this app.
- API keys, with which programs sign in, are in :mod:`smarter.apps.core.drf`.
- Passwords and API keys for other services, such as those of an LLM provider, are in
  :mod:`smarter.apps.core.secret`.
- The record of who did what is the Smarter Journal, :mod:`smarter.apps.core.journal`. The reports read it.
- Smarter issues no invoices and collects no money. A charge is a record of a cost, which an organization can use to
  bill its departments or clients itself.
"""
