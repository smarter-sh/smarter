"""
Celery tasks that gather the data of the proxy app's reports.

- :mod:`~smarter.apps.proxy.tasks.reports.usage`: record a request that a Proxy forwards, refuses or cannot
  forward, for its usage reports (:mod:`smarter.apps.proxy.reports.usage`).
- :mod:`~smarter.apps.proxy.tasks.reports.month_end`: email the month-end usage report to its distribution lists
  (:mod:`smarter.apps.proxy.reports.month_end_delivery`).
"""
