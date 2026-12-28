"""
Celery tasks of the llmtool app, and how everything else queues them.

- :mod:`~smarter.apps.backoffice.llmtool.tasks.plugins`: record why a plugin was selected, and its charges (not
  implemented).
- :mod:`~smarter.apps.backoffice.llmtool.tasks.extensions`: check the installed Extensions for updates. Celery Beat runs
  it.
- :mod:`~smarter.apps.backoffice.llmtool.tasks.tool_calls`: run a tool call, in the tool worker or the Extension worker
  (ADR-038).
- :mod:`~smarter.apps.backoffice.llmtool.tasks.approvals`: record and decide requests for approval of a tool call, and
  expire those that waited too long. Celery Beat sends the expiry.
- :mod:`~smarter.apps.backoffice.llmtool.tasks.actions`: send what the LLM's action tools queued: an email or a Slack
  message.
- :mod:`~smarter.apps.backoffice.llmtool.tasks.queue`: the ``queue_*`` functions, the one place that queues these tasks
  (ADR-030, rule 10, issue #1098).

The package exports the ``queue_*`` functions, never a task. Celery registers each task when it imports the package:
``queue`` imports the action, approval, plugin and tool-call modules, and the extensions module is imported here for
Celery Beat's task. Each task names itself ``smarter.apps.llmtool.tasks.<function>``
(:data:`~smarter.apps.backoffice.llmtool.const.TASK_NAME_PREFIX`), which the tool worker's registry and Beat's schedule
use. Anything else is imported from its own module.
"""

# Celery registers a task when its module is imported. queue imports the modules of the tasks that are queued; the
# module of the task that only Celery Beat sends is imported here.
from . import extensions  # noqa: F401
from .queue import (
    queue_create_plugin_selector_history,
    queue_decide_tool_call_approval,
    queue_post_action_slack_message,
    queue_record_tool_call_approval,
    queue_run_tool_call,
    queue_send_action_email,
)

__all__ = [
    "queue_create_plugin_selector_history",
    "queue_decide_tool_call_approval",
    "queue_post_action_slack_message",
    "queue_record_tool_call_approval",
    "queue_run_tool_call",
    "queue_send_action_email",
]
