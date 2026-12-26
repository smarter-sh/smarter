"""Test the module that queues the account app's Celery tasks, :mod:`smarter.apps.core.account.tasks.queue` (#1098)."""

from unittest.mock import patch

from smarter.apps.core.account import tasks
from smarter.apps.core.account.const import TASK_NAME_PREFIX
from smarter.apps.core.account.tasks import queue
from smarter.apps.core.journal.context import journal_context, new_journal_key
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.unittest.queued_tasks import QueueConventionTests, queued_tasks_of

from .base_classes import TestAccountQueuedTasksMixin
from .mixins import TestAccountMixin

PREFIX = f"{TASK_NAME_PREFIX}."

QUEUED_TASKS = {
    "create_charge": f"{PREFIX}create_charge",
    "create_data_export": f"{PREFIX}create_data_export",
}
"""The Celery name of each task that queue.py queues: the names that tasks.py gave them, kept in the package."""

BEAT_TASKS = (
    "aggregate_records",
    "delete_expired_data_exports",
    "evaluate_budget_constraints",
    "send_slack_invitation_emails",
)
"""The tasks that only Celery Beat sends, by their names, which its schedule names."""

SWITCH_IS_ACTIVE = "smarter.lib.django.waffle.switch_is_active"
"""Where the journal context reads the ENABLE_JOURNAL switch."""


def only_the_journal_switch(switch_name, *args, **kwargs) -> bool:
    """Stand in for waffle's ``switch_is_active()`` with only ENABLE_JOURNAL on."""
    retval = switch_name == SmarterWaffleSwitches.ENABLE_JOURNAL
    return retval


class TestAccountQueue(TestAccountMixin, TestAccountQueuedTasksMixin, QueueConventionTests):
    """
    Test that only ``queue.py`` and Celery Beat queue the account app's tasks, and what a charge is queued with.

    ``QueueConventionTests`` provides the tests that every app's queue module must pass. A charge that is queued inside
    a ``journal_context`` carries the request's journal key, unless the caller names another or the journal is off. The
    tasks are replaced by :class:`~smarter.apps.core.account.tests.base_classes.TestAccountQueuedTasksMixin`, and
    :meth:`queued_journal_keys` reads the queued calls.
    """

    queue_module = queue
    tasks_package = tasks
    task_name_prefix = PREFIX
    queued_task_names = QUEUED_TASKS
    not_queued = frozenset(BEAT_TASKS)

    def test_beat_tasks_keep_their_names(self):
        """Celery Beat's schedule uses the names of these tasks, so they may not change."""
        # pylint: disable=import-outside-toplevel
        from smarter.workers.celery import app

        for name in BEAT_TASKS:
            with self.subTest(task=name):
                self.assertIn(f"{PREFIX}{name}", app.tasks)

    def test_the_mixin_patches_every_queued_task(self):
        """Each task that queue.py holds is patched, its delay and its apply_async, so a new one can't be missed."""
        self.assertEqual(set(self.account_tasks), set(QUEUED_TASKS))
        for name, task in queued_tasks_of(queue).items():
            with self.subTest(task=name):
                self.assertIs(task.delay, self.account_tasks[name].delay)
                self.assertIs(task.apply_async, self.account_tasks[name].apply_async)

    def test_create_charge(self):
        """A charge is queued with every value the task records."""
        queue.queue_create_charge("test://charge", "prompt_completion", 10, 5, 15, provider="openai", model="gpt-4o")
        self.assertEqual(
            self.account_calls("create_charge"),
            [
                {
                    "resource_locator": "test://charge",
                    "charge_type": "prompt_completion",
                    "prompt_tokens": 10,
                    "completion_tokens": 5,
                    "total_tokens": 15,
                    "provider": "openai",
                    "model": "gpt-4o",
                    "journal_key": None,
                    "priced_as": None,
                }
            ],
        )

    def queued_journal_keys(self) -> list:
        """Return the ``journal_key`` of each ``create_charge`` that was queued."""
        retval = [call["journal_key"] for call in self.account_calls("create_charge")]
        return retval

    def test_create_charge_takes_the_journal_contexts_key(self):
        """Inside a journal_context, while the journal is on, a charge carries the request's journal key."""
        with patch(SWITCH_IS_ACTIVE, side_effect=only_the_journal_switch):
            with journal_context("test://charge") as journal_key:
                queue.queue_create_charge("test://charge", "prompt_completion", 10, 5, 15)
        self.assertIsNotNone(journal_key)
        self.assertEqual(self.queued_journal_keys(), [journal_key])

    def test_create_charge_has_no_journal_key_while_the_journal_is_off(self):
        """While the ENABLE_JOURNAL switch is off, a journal_context has no key, and neither does the charge."""
        with patch(SWITCH_IS_ACTIVE, return_value=False):
            with journal_context("test://charge") as journal_key:
                queue.queue_create_charge("test://charge", "prompt_completion", 10, 5, 15)
        self.assertIsNone(journal_key)
        self.assertEqual(self.queued_journal_keys(), [None])

    def test_create_charge_an_explicit_journal_key_wins(self):
        """A caller's own journal key, e.g. a guardrail call's entry, is queued instead of the context's."""
        explicit_key = new_journal_key()
        with patch(SWITCH_IS_ACTIVE, side_effect=only_the_journal_switch):
            with journal_context("test://charge") as journal_key:
                queue.queue_create_charge("test://charge", "prompt_completion", 10, 5, 15, journal_key=explicit_key)
        self.assertNotEqual(journal_key, explicit_key)
        self.assertEqual(self.queued_journal_keys(), [explicit_key])
