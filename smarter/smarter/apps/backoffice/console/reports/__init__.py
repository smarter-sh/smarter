"""
The Reports page's reports that combine accounts with other apps' resources, or with the journal.

- :mod:`~smarter.apps.backoffice.console.reports.accounts`: the account summary, one row per account, with its users,
  its usage in one month and its LLMClients that wait to be deployed.
- :mod:`~smarter.apps.backoffice.console.reports.progress`: a class's progress, one row per student, and a student's
  own.
- :mod:`~smarter.apps.backoffice.console.reports.latency`: how long requests took, and the slowest of them.
- :mod:`~smarter.apps.backoffice.console.reports.errors`: the requests that failed, and why.

The reports of the account's own data are :mod:`smarter.apps.core.account.reports`. The web console's api serves both,
from :mod:`smarter.apps.backoffice.console.api.web.reports`.
"""
