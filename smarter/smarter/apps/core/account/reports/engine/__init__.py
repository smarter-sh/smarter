"""
The common report engine: usage reports for any kind of resource, from its journal entries and charges.

Most Smarter resources need the same three reports: the usage of one resource over time, the history of its requests,
and a summary of all resources of its kind. The engine builds them, so that an app needs only to declare what counts as
the usage of its kind of resource. LLMClients, Smarter API keys, CustomDomains, Extensions, plugins, MCPClients,
Vectorsearches and vectorstores use the engine.

**How it works**

For example, the ``llmclient`` app adds usage reports of LLMClients in two steps:

1. Its ``reports`` package declares a subclass of
   :class:`~smarter.apps.core.account.reports.engine.usage.ResourceReportKind`, which states which charges and journal
   entries are an LLMClient's.
2. Its ``api/web/reports`` package subclasses the engine's views with that kind, and mounts them.

**What it provides**

- :mod:`~smarter.apps.core.account.reports.engine.usage`: the base classes of the kinds, and the functions that build
  the three reports.
- :mod:`~smarter.apps.core.account.reports.engine.views`: the base classes of the web API's views.
- :mod:`~smarter.apps.core.account.reports.engine.resources`: the names of the resources to which a charge's or a
  journal entry's record locator refers.
- :mod:`~smarter.lib.reports.engine.contract`: the reports' JSON, as Pydantic models. ``make resource-usage-contract``
  exports their JSON Schema, ``resource-usage.schema.json``.

Proxies and Providers have reports of their own, which the engine doesn't build.
"""
