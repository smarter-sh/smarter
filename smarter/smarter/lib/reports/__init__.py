"""
Building blocks of Smarter's usage reports, shared by every resource that reports its usage over time.

A Proxy's reports (:mod:`smarter.apps.backoffice.proxy.reports.usage`) and a Provider's
(:mod:`smarter.apps.backoffice.provider.reports.usage`) group their records into the same days, weeks, months and
years, and default to the same ranges: :mod:`smarter.lib.reports.periods`. Their contracts' JSON shares
:mod:`smarter.lib.reports.contract`, and the common report engine's JSON is :mod:`smarter.lib.reports.engine.contract`.

These modules depend on no app. The ones that read the journal, the charges and the accounts are the account app's:
who may see which records (:mod:`smarter.apps.core.account.reports.scope`), the journal entries of a report
(:mod:`smarter.apps.core.account.reports.entries`), and the common report engine
(:mod:`smarter.apps.core.account.reports.engine`), which builds the reports of every other kind of resource
(LLMClients, Smarter API keys, CustomDomains, Extensions, LLM tools, MCPClients).
"""
