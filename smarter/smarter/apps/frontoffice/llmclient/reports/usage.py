"""
The definition of the usage reports of LLMClients: their prompts, errors, LLM calls, tokens and cost.

Each prompt to an LLMClient has a journal entry with the LLMClient's record locator, and each LLM call that results from
it is charged to the LLMClient, with the journal key of the prompt. This includes the calls of its Guardrails. The
report engine, :mod:`smarter.apps.core.account.reports.engine.usage`, builds the reports from these entries and charges.
Among its breakdowns:

- ``sources`` separates the LLMClient's own calls from those of each Guardrail, which shows the cost of a Guardrail.
- ``providers`` and ``models`` show which Provider and model answered the calls.
- ``tools`` counts the calls of plugins, MCPClients, Extensions and Vectorsearches.
- ``commands`` and ``statuses`` show the kinds of request, and how they ended.
"""

from typing import Optional

from django.db.models import CharField, Expression, F
from django.db.models.functions import Coalesce

from smarter.apps.core.account.reports.charges import call_sibling_locator
from smarter.apps.core.account.reports.engine.usage import ResourceReportKind
from smarter.apps.frontoffice.llmclient.models import LLMClient


class LLMClientReportKind(ResourceReportKind):
    """
    The declaration of the LLMClient to the report engine.

    It uses the defaults of :class:`~smarter.apps.core.account.reports.engine.usage.ResourceReportKind`, except that it
    attributes each LLM call to the Guardrail that made it.
    """

    kind = "llmclient"
    """The kind's name in the reports' JSON."""

    model = LLMClient
    """The model whose instances the reports describe."""

    def source_column(self) -> Optional[Expression]:
        """
        Return the expression for the ``sources`` breakdown: the resource that made each LLM call.

        :returns: The record locator of the Guardrail that made the call, or else that of the LLMClient.
        """
        retval = Coalesce(call_sibling_locator("guardrail"), F("resource_locator"), output_field=CharField())
        return retval


LLMCLIENT_REPORTS = LLMClientReportKind()
"""The instance of :class:`LLMClientReportKind` that the api views and the A/B test report use."""


__all__ = ["LLMCLIENT_REPORTS", "LLMClientReportKind"]
