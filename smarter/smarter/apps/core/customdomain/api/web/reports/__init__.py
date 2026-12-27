"""
The web console's API for the usage reports of custom domains.

An organization that serves its applications on ``llm.example.com`` can see how much they are used, and what they
cost, in one report for the domain. The console draws the report from the JSON that this package returns.

- :mod:`~smarter.apps.core.customdomain.api.web.reports.views` contains the three views: a summary of all the user's
  domains, the usage report of one domain, and the history of its requests. They are subclasses of the views in
  :mod:`smarter.apps.core.account.reports.engine.views`.
- :mod:`~smarter.apps.core.customdomain.api.web.reports.urls` mounts them at ``/api/web/customdomain/reports/``.

:mod:`smarter.lib.reports.engine.contract` defines the JSON of the responses, and
:mod:`smarter.apps.core.customdomain.reports.usage` what the reports count.
"""
