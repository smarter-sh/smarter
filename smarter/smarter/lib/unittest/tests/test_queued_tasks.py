"""Test :mod:`smarter.lib.unittest.queued_tasks`'s scan of the calls that queue a task."""

import tempfile
from pathlib import Path

from smarter.lib.unittest.base_classes import SmarterTestBase
from smarter.lib.unittest.queued_tasks import calls_that_queue, queueing_calls

MODULE = '''"""A module that queues tasks.

Its docstring's ``example_task.delay()`` is not a call.
"""
from functools import partial

from smarter.lib.celery_conf.publish import delay_through_breaker


def queue_things(thing_id):
    # a comment's other_task.delay(thing_id) is not a call.
    example_task.delay(thing_id)
    tasks.other_task.apply_async(args=(thing_id,), countdown=5)
    delay_through_breaker(journal_task, {"id": thing_id})
    send = partial(example_task.delay, thing_id)
    return send
'''


class TestQueueingCalls(SmarterTestBase):
    """Test that the scan finds the calls that queue, and only those."""

    def setUp(self):
        super().setUp()
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.app = self.root / "app"
        (self.app / "tasks").mkdir(parents=True)
        (self.app / "tests").mkdir()
        self.module = self.app / "services.py"
        self.module.write_text(MODULE, encoding="utf-8")
        self.queue_module = self.app / "tasks" / "queue.py"
        self.queue_module.write_text(MODULE, encoding="utf-8")
        (self.app / "tests" / "test_services.py").write_text(MODULE, encoding="utf-8")

    def test_queueing_calls(self):
        """The three calls are found, with their tasks; the docstring, the comment and the partial are not."""
        calls = queueing_calls(self.module)
        self.assertEqual([task for _line, task in calls], ["example_task", "tasks.other_task", "journal_task"])
        self.assertEqual([line for line, _task in calls], [12, 13, 14])

    def test_calls_that_queue_skips_the_allowed_modules_and_the_tests(self):
        """Only the module outside the queue module and the tests is reported."""
        found = calls_that_queue(self.app, {self.queue_module}, self.root)
        self.assertEqual(
            found,
            [
                "app/services.py:12 example_task",
                "app/services.py:13 tasks.other_task",
                "app/services.py:14 journal_task",
            ],
        )

    def test_calls_that_queue_of_some_tasks(self):
        """With task names, only the calls of those tasks are reported, by the last part of the task's expression."""
        found = calls_that_queue(self.app, {self.queue_module}, self.root, {"other_task"})
        self.assertEqual(found, ["app/services.py:13 tasks.other_task"])
