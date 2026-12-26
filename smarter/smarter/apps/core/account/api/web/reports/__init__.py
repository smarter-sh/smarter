"""
The contract of the web console's account reports, which show who uses an organization's AI, and what comes of it.

The people who are responsible for an account need such reports: an instructor who wants to see which students are
stuck, a manager who has to explain last month's costs, or an administrator who looks for API keys that are about to
expire. The Reports page of the web console answers them, for example with the progress of a class, the history of
the budgets, and the requests that failed.

The page is a React app in a repository of its own, so both sides need the same description of the data. This package
is that description:

- :mod:`~smarter.apps.core.account.api.web.reports.contract` defines each request and response as a Pydantic model.
- ``account-reports.schema.json`` is the JSON Schema that ``manage.py export_account_reports_schema`` generates from the
  models, and from which the web console generates its TypeScript types.

The package contains no views. :mod:`smarter.apps.backoffice.console.api.web.reports.views` serves the reports, under
``/api/web/account/reports/``.
"""
