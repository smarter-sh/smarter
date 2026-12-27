"""
The usage reports of API keys in the web console's API: what each key is used for, and what it costs.

An API key represents a program, so the reports answer questions about programs. How much did the website's chat cost in
May? Which requests of the nightly script failed? Which keys has nobody used this year, so that they can be deleted?

- :mod:`~smarter.apps.core.drf.api.web.reports.views` has a view for each of the three reports: the summary of all keys,
  the usage of one key, and its history of requests.
- :mod:`~smarter.apps.core.drf.api.web.reports.urls` has their URLs, under ``/api/web/authtoken/reports/``.

The report engine that every kind of resource shares, :mod:`smarter.apps.core.account.reports.engine`, builds them.
:mod:`smarter.apps.core.drf.reports.usage` declares what counts as the usage of an API key, and
:mod:`smarter.lib.reports.engine.contract` defines the JSON.
"""
