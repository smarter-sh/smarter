"""
The common report engine: the usage reports of any kind of resource, from its journal entries and charges.

LLMClients, Smarter API keys, CustomDomains, Extensions, LLM tools and MCPClients report their usage through it.
Each of those apps declares only its kind of resource (a :class:`~smarter.apps.core.account.reports.engine.usage.ResourceReportKind`,
in its own ``reports`` package) and mounts the engine's views for it (in its ``api/web/reports`` package). The engine
does the rest:

- :mod:`~smarter.apps.core.account.reports.engine.usage`: the kinds, and the three reports built for each: a resource's usage, its
  history of requests, and the summary of every resource of the kind;
- :mod:`~smarter.lib.reports.engine.contract`: the reports' JSON, as Pydantic models, and its committed JSON Schema
  (``resource-usage.schema.json``, ``make resource-usage-contract``);
- :mod:`~smarter.apps.core.account.reports.engine.resources`: the names of the resources that a charge's locator points to;
- :mod:`~smarter.apps.core.account.reports.engine.views`: the web api's views, which each app subclasses with its kind.

A Proxy's and a Provider's reports are not built by the engine: they have reports of their own, sent at month end.
"""
