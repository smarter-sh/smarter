"""
The web console's Approvals page: the single-page console's (ADR-035).

The console renders it at ``/llm-tools/approvals/``, the page that each approver's email links to. It lists the requests
for approval of a tool call that the signed-in user may decide, and lets them allow or deny each one that waits. Its api
is :mod:`smarter.apps.backoffice.llmtool.api.web.approvals`. See :mod:`smarter.apps.backoffice.llmtool.approvals`.
"""

from smarter.apps.core.platform.console.app import ConsoleAppView


class ToolCallApprovalsView(ConsoleAppView):
    """The Approvals page, ``/llm-tools/approvals/``: the single-page console's."""
