"""
An LLMClient's usage reports: its prompts, errors, LLM calls, tokens and cost, and who and what used it.

Every prompt sent to an LLMClient is journaled with the LLMClient's record locator, inside a
:func:`~smarter.apps.core.journal.context.journal_context`, and every LLM call that it makes is charged to the LLMClient,
with the prompt's journal key: the calls of the LLMClient's own model, and those of its guardrails. The reports are
built from those, by :mod:`smarter.apps.core.account.reports.engine.usage`:

- ``sources`` separates the LLMClient's own calls from each Guardrail's, so a guardrail's cost is visible;
- ``providers`` and ``models`` say which Provider and model answered each call;
- ``tools`` counts the plugins, MCPClients, Extensions and Vectorsearches that its LLM called;
- ``commands`` and ``statuses`` say what the requests were, and how they failed.
"""

from typing import Optional

from django.db.models import CharField, Expression, F
from django.db.models.functions import Coalesce

from smarter.apps.core.account.reports.charges import call_sibling_locator
from smarter.apps.core.account.reports.engine.usage import ResourceReportKind
from smarter.apps.frontoffice.llmclient.models import LLMClient


class LLMClientReportKind(ResourceReportKind):
    """What an LLMClient's reports count: its prompts and its LLM calls, its guardrails' included."""

    kind = "llmclient"
    model = LLMClient

    def source_column(self) -> Optional[Expression]:
        """The Guardrail that made the call, else the LLMClient itself."""
        retval = Coalesce(call_sibling_locator("guardrail"), F("resource_locator"), output_field=CharField())
        return retval


LLMCLIENT_REPORTS = LLMClientReportKind()
"""The LLMClient reports' kind."""


__all__ = ["LLMCLIENT_REPORTS", "LLMClientReportKind"]
