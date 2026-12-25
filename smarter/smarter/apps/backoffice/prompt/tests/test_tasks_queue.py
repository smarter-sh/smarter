"""Test smarter.apps.backoffice.prompt.tasks.queue, the one place that queues the prompt app's Celery tasks (#1098)."""

from unittest.mock import patch

from smarter.apps.backoffice.prompt import tasks
from smarter.apps.backoffice.prompt.const import TASK_NAME_PREFIX
from smarter.apps.backoffice.prompt.models import ContentChoice
from smarter.apps.backoffice.prompt.tasks import queue
from smarter.lib.openai.messages import user_message
from smarter.lib.unittest.queued_tasks import QueueConventionTests, queued_tasks_of

from .base_classes import TestPromptQueuedTasksMixin

PREFIX = f"{TASK_NAME_PREFIX}."

QUEUED_TASKS = {
    "create_prompt_plugin_usage": f"{PREFIX}create_prompt_plugin_usage",
    "create_prompt_tool_call_history": f"{PREFIX}create_prompt_tool_call_history",
    "delete_prompt_media_object": f"{PREFIX}delete_prompt_media_object",
    "prepare_prompt_attachment": f"{PREFIX}prepare_prompt_attachment",
    "save_prompt_media": f"{PREFIX}save_prompt_media",
    "save_content_choice": f"{PREFIX}save_content_choice",
    "save_content_choice_answer": f"{PREFIX}save_content_choice_answer",
    "save_prompt_message": f"{PREFIX}save_prompt_message",
}
"""The Celery name of each task that queue.py queues: the names that tasks.py gave them, kept in the package."""


def run_on_commit_now():
    """
    Patch the queue module's ``transaction.on_commit`` to run its function at once.

    :returns: The patcher.
    """
    return patch.object(queue.transaction, "on_commit", side_effect=lambda func: func())


class TestPromptQueue(TestPromptQueuedTasksMixin, QueueConventionTests):
    """Every prompt task is queued by queue.py, or sent by Celery Beat, and nothing else."""

    queue_module = queue
    tasks_package = tasks
    task_name_prefix = PREFIX
    queued_task_names = QUEUED_TASKS
    # Celery Beat sends them, by their names.
    not_queued = frozenset({"aggregate_prompt_history", "purge_prompt_history"})

    def test_the_mixin_patches_every_queued_task(self):
        """Each task that queue.py holds is patched, its delay and its apply_async, so a new one can't be missed."""
        self.assertEqual(set(self.prompt_tasks), set(QUEUED_TASKS))
        for name, task in queued_tasks_of(queue).items():
            with self.subTest(task=name):
                self.assertIs(task.delay, self.prompt_tasks[name].delay)
                self.assertIs(task.apply_async, self.prompt_tasks[name].apply_async)

    def test_prompt_message(self):
        message = user_message("hi")
        with run_on_commit_now() as on_commit:
            queue.queue_save_prompt_message(7, 3, message)
        on_commit.assert_called_once()
        self.prompt_tasks["save_prompt_message"].delay.assert_called_once_with(7, 3, message)

    def test_tool_call_history(self):
        with run_on_commit_now():
            queue.queue_create_prompt_tool_call_history(7, 3, "search", "{}", {"q": 1}, {"r": 2})
        self.prompt_tasks["create_prompt_tool_call_history"].delay.assert_called_once_with(
            7, 3, "search", "{}", {"q": 1}, {"r": 2}, message_id="", resource_locator="", output=""
        )

    def test_plugin_usage(self):
        with run_on_commit_now():
            queue.queue_create_prompt_plugin_usage(7, 3, "hello")
        self.prompt_tasks["create_prompt_plugin_usage"].delay.assert_called_once_with(
            prompt_id=7, plugin_id=3, input_text="hello"
        )

    def test_content_choice(self):
        """A question is queued with its natural key and the fields that the prompt set, never as a model instance."""
        row = ContentChoice(prompt_id=7, message_id="m1", kind=ContentChoice.Kinds.RATING, question="How was it?")
        with run_on_commit_now():
            queue.queue_save_content_choice(row)
        stand_in = self.prompt_tasks["save_content_choice"]
        stand_in.delay.assert_called_once()
        args = stand_in.delay.call_args.args
        self.assertEqual(args[:2], (7, "m1"))
        self.assertEqual(args[2]["kind"], ContentChoice.Kinds.RATING)
        self.assertEqual(args[2]["question"], "How was it?")
        self.assertFalse(stand_in.delay.call_args.kwargs["interview"])

    def test_content_choice_answer(self):
        with run_on_commit_now():
            queue.queue_save_content_choice_answer(7, "m1", [2], other="", no_opinion=False, correct=True, points=1.0)
        self.prompt_tasks["save_content_choice_answer"].delay.assert_called_once_with(
            7, "m1", [2], other="", no_opinion=False, correct=True, points=1.0
        )
