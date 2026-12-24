"""
Tool call approvals: a person who must allow an LLM tool call before it runs.

Any tool can require an approver: every kind of plugin, an Extension's tools, an MCPClient's tools
and a Vectorsearch. A resource can declare its own (an MCPClient's ``requireApproval`` globs), and an
LLMClient adds tools by name, of any kind, in ``spec.config.approval``, which also says who approves
and how long a request waits. The cart, memory and question tools never wait.

The approval always comes before the call. When the LLM asks for a tool that requires one, the prompt
stops with the call unanswered, and a :class:`~smarter.apps.backoffice.llmtool.models.ToolCallApproval`
row records the request, with the exact arguments the approver will see. Each approver gets an email
that links to the console's Approvals page. When one of them allows the call, a Celery task runs it
with exactly those arguments and continues the same prompt, billed as that prompt would have been. A
denial, a cancel by the person chatting, or the request's expiry answers the call with a denial
instead, and the LLM is told why. The journal records only the end result.

The modules of this package:

- :mod:`.context`: what a decision carries into the continued prompt, and the context variable that
  holds it while the prompt runs.
- :mod:`.approvers`: which tools wait for an approver, who may approve them, and the texts the LLM is
  given when nobody can, or when a request is denied.
- :mod:`.requests`: recording a request and notifying its approvers.
- :mod:`.decisions`: deciding a request, the one writer of every decision (approve, deny, cancel and
  expire), which finishes the prompt and journals the result.
"""
