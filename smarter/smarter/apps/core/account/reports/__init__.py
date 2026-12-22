"""
Reports built from charges, shared by every resource that reports its usage, and the account reports of the account's own.

data.

The reports that combine accounts with other apps' resources, the account summary and a class's progress, are the
dashboard's: :mod:`smarter.apps.backoffice.dashboard.reports`.

- :mod:`~smarter.apps.core.account.reports.charges`: a request's charges, joined by their journal key, and the names of
  the users, accounts and API keys that they were charged to.
- :mod:`~smarter.apps.core.account.reports.users`: the account reports: the user list, banded by account, and a user's
  detail, with their usage by month and the resources that they own.
- :mod:`~smarter.apps.core.account.reports.budgets`: every budget's spending in its last billing periods.

The credentials report is drf's (:mod:`smarter.apps.core.drf.reports.credentials`), and the latency and errors
reports, which read the journal, are the dashboard's (:mod:`smarter.apps.backoffice.dashboard.reports`).
"""
