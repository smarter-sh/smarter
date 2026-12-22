"""Test smarter.apps.backoffice.llmtool.tasks.queue, the one place that queues the llmtool app's Celery tasks (#1098)."""

from smarter.apps.backoffice.llmtool import tasks
from smarter.apps.backoffice.llmtool.const import TASK_NAME_PREFIX
from smarter.apps.backoffice.llmtool.tasks import queue
from smarter.lib.unittest.queued_tasks import QueueConventionTests, queued_tasks_of

from .base_classes import TestLLMToolQueuedTasksMixin

PREFIX = f"{TASK_NAME_PREFIX}."

QUEUED_TASKS = {
    "create_plugin_selector_history": f"{PREFIX}create_plugin_selector_history",
    "run_tool_call": f"{PREFIX}run_tool_call",
}
"""The Celery name of each task that queue.py queues: the names that tasks.py gave them, kept in the package."""


class TestLLMToolQueue(TestLLMToolQueuedTasksMixin, QueueConventionTests):
    """
    Every llmtool task is queued by queue.py, and nothing else.

    Celery Beat sends check_extension_updates, and nothing queues create_plugin_charge, which isn't implemented.
    """

    queue_module = queue
    tasks_package = tasks
    task_name_prefix = PREFIX
    queued_task_names = QUEUED_TASKS
    not_queued = frozenset({"check_extension_updates", "create_plugin_charge"})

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
