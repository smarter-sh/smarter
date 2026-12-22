"""
Building blocks of Smarter's usage reports, shared by every resource that reports its usage over time.

A Proxy's reports (:mod:`smarter.apps.backoffice.proxy.reports.usage`) and a Provider's
(:mod:`smarter.apps.backoffice.provider.reports.usage`) group their records into the same days, weeks, months and years, default
to the same ranges, and show each user the same share of the records: :mod:`smarter.lib.reports.periods` and
:mod:`smarter.lib.reports.scope`. Their contracts' JSON shares :mod:`smarter.lib.reports.contract`, and their
journal entries are filtered, counted and paged by :mod:`smarter.lib.reports.entries`.

Every other kind of resource (LLMClients, Smarter API keys, CustomDomains, Extensions, LLM tools, MCPClients) has its
reports built by the common report engine, :mod:`smarter.lib.reports.engine`, from the same building blocks.
"""
