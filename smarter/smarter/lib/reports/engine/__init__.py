"""
The contract of the common report engine's JSON.

:mod:`~smarter.lib.reports.engine.contract` models the reports' JSON with Pydantic, and writes its committed JSON
Schema, ``resource-usage.schema.json``, which ``make resource-usage-contract`` regenerates and the web console
copies. The engine that builds the reports reads the journal, the charges and the accounts, so it is the account
app's: :mod:`smarter.apps.core.account.reports.engine`.
"""
