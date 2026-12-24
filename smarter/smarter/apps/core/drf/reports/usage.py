"""
A Smarter API key's usage reports: every request that it authenticated, and the LLM calls that they made.

Every journaled request records the API key that authenticated it (``SAMJournal.api_key_locator``): a cli command, an
LLMClient's prompt, a Proxy's request. Every LLM call of an LLMClient's prompt or a Proxy's request is charged to
the key too, with the request's journal key. The reports are built from those, by :mod:`smarter.apps.core.account.reports.engine.usage`:

- ``commands`` says what the key was used for, e.g. ``apply`` of an LLMClient, or ``prompt``;
- ``sources`` says which LLMClients, Proxies and Guardrails made its LLM calls, and ``providers`` and ``models``
  which answered them;
- ``tools`` counts the tools that its prompts' LLMs called;
- ``statuses`` says how its requests failed, e.g. 401 or 403;
- the summary's ``lastUsedAt`` finds the keys that nobody uses any more.

A key belongs to one user, so its reports have no breakdown by user, account or key.
"""

from smarter.apps.core.account.reports.engine.usage import ResourceReportKind
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.lib.reports.engine.contract import Breakdown


class ApiKeyReportKind(ResourceReportKind):
    """What a Smarter API key's reports count: the requests that it authenticated, and their LLM calls."""

    kind = "apikey"
    model = SmarterAuthToken
    lookup_field = "key_id"
    entry_column = "api_key_locator"
    breakdowns: tuple[Breakdown, ...] = ("models", "providers", "sources", "tools", "commands", "statuses")


API_KEY_REPORTS = ApiKeyReportKind()
"""The API key reports' kind."""


__all__ = ["API_KEY_REPORTS", "ApiKeyReportKind"]
