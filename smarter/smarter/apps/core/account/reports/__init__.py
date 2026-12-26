"""
Account reports: what an organization's users, budgets and resources have used and spent.

Smarter records two things about each request: a journal entry, which states who sent the request and how it ended, and
charges, which state how many tokens it used and what it cost. The modules of this package combine the two into reports,
so no resource has to record its own usage.

**What it provides**

- :mod:`~smarter.apps.core.account.reports.charges`: queries of charges. It relates the charges of one request to each
  other by their journal key, and resolves the users, accounts and API keys that were charged to their names.
- :mod:`~smarter.apps.core.account.reports.entries`: queries of journal entries, which it filters, counts and pages.
- :mod:`~smarter.apps.core.account.reports.scope`: the rule that decides whose records a user may see.
- :mod:`~smarter.apps.core.account.reports.users`: the account reports, which are the list of users, grouped by account,
  and the detail of one user, with their usage by month and the resources that they own.
- :mod:`~smarter.apps.core.account.reports.budgets`: the budget history, which shows the spending against every attached
  budget in its most recent billing periods.
- :mod:`~smarter.apps.core.account.reports.engine`: the common report engine, which builds the usage reports of every
  kind of resource that doesn't have reports of its own.

**Reports in other packages**

- The account summary and a class's progress combine accounts with the resources of other apps, and the latency and
  errors reports read the journal. They are in :mod:`smarter.apps.backoffice.console.reports`.
- The credentials report is in :mod:`smarter.apps.core.drf.reports.credentials`.
- A Provider's and a Proxy's reports are in :mod:`smarter.apps.backoffice.provider.reports` and
  :mod:`smarter.apps.backoffice.proxy.reports`.
"""
