"""
Reports built from charges, shared by every resource that reports its usage, and the account reports.

- :mod:`~smarter.apps.account.reports.charges`: a request's charges, joined by their journal key, and the names of
  the users, accounts and API keys that they were charged to.
- :mod:`~smarter.apps.account.reports.users`: the account reports: the user list, banded by account, and a user's
  detail, with their usage by month and the resources that they own.
- :mod:`~smarter.apps.account.reports.accounts`: the account summary, one row per account, with its users and its
  usage in one month.
- :mod:`~smarter.apps.account.reports.progress`: a class's progress, one row per student, and a student's own.
- :mod:`~smarter.apps.account.reports.budgets`: every budget's spending in its last billing periods.
- :mod:`~smarter.apps.account.reports.credentials`: every Secret and Smarter API key, with its last use and expiry.
- :mod:`~smarter.apps.account.reports.latency`: how long requests took, and the slowest of them.
- :mod:`~smarter.apps.account.reports.errors`: the requests that failed, and why.
"""
