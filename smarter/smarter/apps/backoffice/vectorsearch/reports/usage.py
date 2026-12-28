"""
The usage reports of a Vectorsearch: the calls of its tool, and the prompts whose LLM made them.

When an LLM calls a Vectorsearch as a tool, the call is charged to the Vectorsearch, with the tokens of the LLM call
that called it and the journal key of the prompt. :mod:`smarter.apps.core.account.reports.engine.usage` builds the
reports from those charges and the prompts' journal entries: the calls, the prompts that made them, which of them
failed, who made them, and through which LLMClients (``sources``), Providers and models.

A search that is run from the REST api calls no LLM, so it isn't charged or counted.
"""

from smarter.apps.backoffice.vectorsearch.models import Vectorsearch
from smarter.apps.core.account.models import ChargeTypes
from smarter.apps.core.account.reports.engine.usage import ToolReportKind


class VectorsearchReportKind(ToolReportKind):
    """What a Vectorsearch's reports count: the calls of its tool, and the prompts whose LLM made them."""

    kind = "vectorsearch"
    model = Vectorsearch
    charge_types = (ChargeTypes.TOOL.value,)


VECTORSEARCH_REPORTS = VectorsearchReportKind()
"""The one instance of :class:`VectorsearchReportKind`, which the report views use."""


__all__ = ["VECTORSEARCH_REPORTS", "VectorsearchReportKind"]
