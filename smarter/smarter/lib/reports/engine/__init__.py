"""
The data that the usage reports of the platform's resources return to the web console.

LLMClients, plugins, API keys, custom domains and other resources have the same report: usage by period, by user and by
model, a history of the individual requests, and a summary of all resources of a kind. One engine creates the reports
for all of them, :mod:`smarter.apps.core.account.reports.engine`.

:mod:`~smarter.lib.reports.engine.contract` defines the reports as Pydantic models. ``make resource-usage-contract``
generates a JSON Schema from the models, ``resource-usage.schema.json``, which the web console uses.
"""
