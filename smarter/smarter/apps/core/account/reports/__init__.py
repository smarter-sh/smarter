"""
Reports built from charges and the journal, shared by every resource that reports its usage, and the account reports.

of the account's own.

The reports that combine accounts with other apps' resources, the account summary and a class's progress, are the
dashboard's: :mod:`smarter.apps.backoffice.console.reports`.

- :mod:`~smarter.apps.core.account.reports.charges`: a request's charges, joined by their journal key, and the names of
  the users, accounts and API keys that they were charged to.
- :mod:`~smarter.apps.core.account.reports.users`: the account reports: the user list, banded by account, and a user's
  detail, with their usage by month and the resources that they own.
- :mod:`~smarter.apps.core.account.reports.budgets`: every budget's spending in its last billing periods.
- :mod:`~smarter.apps.core.account.reports.scope`: whose records a user may see in a usage report.
- :mod:`~smarter.apps.core.account.reports.entries`: the journal entries of a usage report, filtered, counted and paged.
- :mod:`~smarter.apps.core.account.reports.engine`: the common report engine, which builds the usage reports of every
  kind of resource that doesn't have reports of its own.

The credentials report is drf's (:mod:`smarter.apps.core.drf.reports.credentials`), and the latency and errors
reports, which read the journal, are the dashboard's (:mod:`smarter.apps.backoffice.console.reports`).
"""
