"""Test smarter.apps.backoffice.llmtool.tasks.queue, the one place that queues the llmtool app's Celery tasks (#1098)."""

from datetime import datetime, timezone

from smarter.apps.backoffice.llmtool import tasks
from smarter.apps.backoffice.llmtool.approvals.context import ApprovalRunContext
from smarter.apps.backoffice.llmtool.approvals.requests import ToolCallApprovalRequest
from smarter.apps.backoffice.llmtool.const import TASK_NAME_PREFIX
from smarter.apps.backoffice.llmtool.tasks import queue
from smarter.lib.unittest.queued_tasks import QueueConventionTests, queued_tasks_of

from .base_classes import TestLLMToolQueuedTasksMixin

PREFIX = f"{TASK_NAME_PREFIX}."

QUEUED_TASKS = {
    "create_plugin_selector_history": f"{PREFIX}create_plugin_selector_history",
    "decide_tool_call_approval": f"{PREFIX}decide_tool_call_approval",
    "post_action_slack_message": f"{PREFIX}post_action_slack_message",
    "record_tool_call_approval": f"{PREFIX}record_tool_call_approval",
    "run_tool_call": f"{PREFIX}run_tool_call",
    "send_action_email": f"{PREFIX}send_action_email",
}
"""The Celery name of each task that queue.py queues: the names that tasks.py gave them, kept in the package."""


class TestLLMToolQueue(TestLLMToolQueuedTasksMixin, QueueConventionTests):
    """
    Every llmtool task is queued by queue.py, and nothing else.

    Celery Beat sends check_extension_updates and expire_tool_call_approvals, and nothing queues create_plugin_charge,
    which isn't implemented.
    """

    queue_module = queue
    tasks_package = tasks
    task_name_prefix = PREFIX
    queued_task_names = QUEUED_TASKS
    not_queued = frozenset({"check_extension_updates", "create_plugin_charge", "expire_tool_call_approvals"})

    def test_the_mixin_patches_every_queued_task(self):
        """Each task that queue.py holds is patched, its delay and its apply_async, so a new one can't be missed."""
        self.assertEqual(set(self.llmtool_tasks), set(QUEUED_TASKS))
        for name, task in queued_tasks_of(queue).items():
            with self.subTest(task=name):
                self.assertIs(task.delay, self.llmtool_tasks[name].delay)

    def test_queue_create_plugin_selector_history(self):
        """The record is queued with the ids and the text that selected the plugin."""
        queue.queue_create_plugin_selector_history(
            plugin_id=7, user_id=None, input_text="weather in Paris?", messages=None, search_term="weather"
        )
        self.assertEqual(
            self.llmtool_calls("create_plugin_selector_history"),
            [
                {
                    "plugin_id": 7,
                    "user_id": None,
                    "input_text": "weather in Paris?",
                    "messages": None,
                    "search_term": "weather",
                }
            ],
        )

    def test_queue_run_tool_call_sends_at_once_and_returns_the_result(self):
        """The call goes to the kind's queue, expires with the caller's timeout, and its result is returned."""
        apply_async = self.llmtool_tasks["run_tool_call"].apply_async
        result = queue.queue_run_tool_call("http", '{"kind": "http"}', None, "tools_queue", 12.5, "call-id")
        self.assertIs(result, apply_async.return_value)
        apply_async.assert_called_once_with(
            args=("http", '{"kind": "http"}', None, "call-id"), queue="tools_queue", expires=12.5
        )

    def test_queue_record_tool_call_approval(self):
        """The request is queued as JSON, which the task validates again."""
        request = ToolCallApprovalRequest(
            prompt_id=3,
            account_id=4,
            tool_call_id="call_1",
            function_name="send_email",
            tool_name="send_email",
            resource_name="mail",
            arguments={"to": "someone"},
            requested_by_id=None,
            approver_ids=[5, 6],
            expires_at=datetime(2026, 12, 23, tzinfo=timezone.utc),
            run_context=ApprovalRunContext(),
        )
        queue.queue_record_tool_call_approval(request)
        calls = self.llmtool_calls("record_tool_call_approval")
        self.assertEqual(calls, [{"request": request.model_dump(mode="json")}])
        queued_request = ToolCallApprovalRequest.model_validate(calls[0]["request"])
        self.assertEqual(queued_request, request)

    def test_queue_decide_tool_call_approval(self):
        """The decision is queued with the request's id, its status, who decided and why."""
        queue.queue_decide_tool_call_approval(approval_id=9, status="denied", decided_by_id=2, reason="cancelled")
        self.assertEqual(
            self.llmtool_calls("decide_tool_call_approval"),
            [{"approval_id": 9, "status": "denied", "decided_by_id": 2, "reason": "cancelled"}],
        )

    def test_queue_post_action_slack_message(self):
        """The message is queued with the LLMClient's and the prompt's ids, and the screened text."""
        queue.queue_post_action_slack_message(llmclient_id=4, prompt_id=11, text="Sam asks for a callback.")
        self.assertEqual(
            self.llmtool_calls("post_action_slack_message"),
            [{"llmclient_id": 4, "prompt_id": 11, "text": "Sam asks for a callback."}],
        )

    def test_queue_send_action_email(self):
        """The email is queued with the LLMClient's and the prompt's ids, and the screened subject and text."""
        queue.queue_send_action_email(llmclient_id=4, prompt_id=11, subject="A seat in Python 101", body="Please call.")
        self.assertEqual(
            self.llmtool_calls("send_action_email"),
            [{"llmclient_id": 4, "prompt_id": 11, "subject": "A seat in Python 101", "body": "Please call."}],
        )
