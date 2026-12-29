"""
A Proxy's reports, built from its journal entries and its charges: nothing is recorded for them alone.

- :mod:`~smarter.apps.backoffice.proxy.reports.usage`: its requests, tokens and cost, per day, week, month or year,
  overall, per user and per Smarter API key: the web console's Usage tab.
- :mod:`~smarter.apps.backoffice.proxy.reports.history`: its requests, one by one, newest first: the web console's
  History tab.
- :mod:`~smarter.apps.backoffice.proxy.reports.month_end`: one month of every Proxy's usage, for one account or the
  whole platform; :mod:`~smarter.apps.backoffice.proxy.reports.month_end_pdf` lays it out as a PDF, and
  :mod:`~smarter.apps.backoffice.proxy.reports.month_end_delivery` emails it to its distribution lists.
"""
