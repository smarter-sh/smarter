"""
What counts as the usage of an API key, for the usage reports that the web console displays.

An API key usually belongs to one program, so its report describes what that program did. The owner of a website sees
how many questions its visitors asked in May, which LLMs answered them, at what cost, and how many requests failed.
Someone whose key was stolen sees what the thief did with it.

Smarter needs no extra records for this. Each journaled request contains the API key that authenticated it
(``SAMJournal.api_key_locator``), whether it was a CLI command, a prompt to an LLMClient, or a request to a Proxy. Each
LLM call that a request causes is charged to the key too, with the key of the request's journal entry. The report
engine, :mod:`smarter.apps.core.account.reports.engine.usage`, combines the two. This module only declares, in
:class:`ApiKeyReportKind`, how to find those that belong to an API key.

**What a report contains**

- ``commands``: what the key was used for, e.g. ``apply`` of an LLMClient, or ``prompt``.
- ``sources``: the LLMClients, Proxies and Guardrails that made its LLM calls, and ``providers`` and ``models``, which
  answered them.
- ``tools``: the tools that the LLMs called.
- ``statuses``: how its requests failed, e.g. with 401 or 403.

There is no breakdown by user, account or API key, because a key belongs to one user, in one account.

The summary of all keys contains when each was last used, which shows those that nobody uses any more.
"""

from smarter.apps.core.account.reports.engine.usage import ResourceReportKind
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.lib.reports.engine.contract import Breakdown


class ApiKeyReportKind(ResourceReportKind):
    """
    Tells the report engine how to report on an API key: which requests are its own, and which breakdowns to show.

    The engine's defaults suit a resource that receives requests, such as an LLMClient. An API key authenticates them
    instead, so this class differs in three ways:

    - ``entry_column``: the key's requests are the journal entries that name it as their API key.
    - ``lookup_field``: a URL identifies a key by its public ``key_id``, because its primary key is a digest.
    - ``breakdowns``: those by user, account and API key are omitted, because a key belongs to one user.

    There is one instance, :data:`API_KEY_REPORTS`, which the views in
    :mod:`smarter.apps.core.drf.api.web.reports.views` pass to the engine.
    """

    kind = "apikey"
    model = SmarterAuthToken
    lookup_field = "key_id"
    entry_column = "api_key_locator"
    breakdowns: tuple[Breakdown, ...] = ("models", "providers", "sources", "tools", "commands", "statuses")


API_KEY_REPORTS = ApiKeyReportKind()
"""The declaration that the views of the API keys' reports use, which is the only instance of its class."""


__all__ = ["API_KEY_REPORTS", "ApiKeyReportKind"]
