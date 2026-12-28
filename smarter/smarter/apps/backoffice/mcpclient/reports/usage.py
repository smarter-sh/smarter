"""
An MCPClient's usage reports: the calls of its MCP server's tools, and the prompts whose LLM made them.

When an LLM calls a tool of an MCPClient's server, the call is charged to the MCPClient, with the tokens of the LLM call
that called it and the journal key of the prompt. The reports are built from those charges and the prompts' journal
entries, by :mod:`smarter.apps.core.account.reports.engine.usage`: its calls, the prompts that made them, which of them
failed, who made them, and through which LLMClients (``sources``), Providers and models.
"""

from smarter.apps.backoffice.mcpclient.models import MCPClient
from smarter.apps.core.account.models import ChargeTypes
from smarter.apps.core.account.reports.engine.usage import ToolReportKind


class MCPClientReportKind(ToolReportKind):
    """
    The kind of an MCPClient's usage reports: they count its tools' calls, and the prompts whose LLM made them.

    See :class:`~smarter.apps.core.account.reports.engine.usage.ToolReportKind` for how the calls are counted.
    """

    kind = "mcpclient"
    model = MCPClient
    charge_types = (ChargeTypes.TOOL.value,)


MCPCLIENT_REPORTS = MCPClientReportKind()
"""The MCPClient reports' kind."""


__all__ = ["MCPCLIENT_REPORTS", "MCPClientReportKind"]
