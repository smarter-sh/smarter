"""
A Proxy's reports, built from its :class:`~smarter.apps.proxy.models.ProxyRequestRecord` rows.

- :mod:`~smarter.apps.proxy.reports.usage`: its requests, tokens and cost, per day, week, month or year, overall,
  per user and per Smarter API key: the web console's Reports tab.
- :mod:`~smarter.apps.proxy.reports.history`: its requests, one by one, newest first: the web console's History tab.
- :mod:`~smarter.apps.proxy.reports.month_end`: one month of every Proxy's usage, for one account or the whole
  platform; :mod:`~smarter.apps.proxy.reports.month_end_pdf` lays it out as a PDF, and
  :mod:`~smarter.apps.proxy.reports.month_end_delivery` emails it to its distribution lists.
"""
