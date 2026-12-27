"""
The usage reports of custom domains: how much the applications on a domain are used, and what they cost.

A custom domain answers no prompts itself, so nothing is ever charged to it. An organization that serves a Proxy for
each of its LLM providers on ``llm.example.com`` still wants one figure for the domain. The reports get it by adding
up the usage of the LLMClient and the Proxies that use the domain.

:mod:`~smarter.apps.core.customdomain.reports.usage` defines which requests and LLM calls count towards a custom
domain. The engine in :mod:`smarter.apps.core.account.reports.engine.usage` builds the reports from that definition,
and the views in :mod:`smarter.apps.core.customdomain.api.web.reports.views` return them to the web console.
"""
