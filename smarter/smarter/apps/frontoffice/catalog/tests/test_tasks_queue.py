"""Test smarter.apps.frontoffice.catalog.tasks: the one place that queues the catalog app's tasks, and the tasks."""

import datetime
from unittest.mock import patch

from django.utils import timezone

from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.frontoffice.catalog import tasks
from smarter.apps.frontoffice.catalog.const import TASK_NAME_PREFIX
from smarter.apps.frontoffice.catalog.models import Catalog
from smarter.apps.frontoffice.catalog.tasks import load, queue
from smarter.apps.frontoffice.catalog.tests.base_classes import (
    TestCatalogQueuedTasksMixin,
)
from smarter.apps.frontoffice.catalog.tests.helpers import catalog_of
from smarter.lib.unittest.queued_tasks import QueueConventionTests, queued_tasks_of

PREFIX = f"{TASK_NAME_PREFIX}."

QUEUED_TASKS = {"load_catalog_task": f"{PREFIX}load_catalog_task"}
"""The Celery name of each task that queue.py queues, which waiting messages use."""

SOURCE = {"url": "https://example.com/menu.json"}
"""A source, as the broker stores a manifest's."""


class TestCatalogQueue(TestAccountMixin, QueueConventionTests, TestCatalogQueuedTasksMixin):
    """Every catalog task is queued by queue.py, or sent by Celery Beat, and nothing else."""

    queue_module = queue
    tasks_package = tasks
    task_name_prefix = PREFIX
    queued_task_names = QUEUED_TASKS
    # Celery Beat sends it, by its name.
    not_queued = frozenset({"load_due_catalogs"})

    def new_catalog(self, name: str, source=None, next_load_at=None) -> Catalog:
        """Save a Catalog of the user's, with a source or not, and delete it after the test."""
        catalog = catalog_of(name)
        catalog.user_profile = self.user_profile
        catalog.source = source
        catalog.next_load_at = next_load_at
        catalog.save()
        self.addCleanup(catalog.delete)
        return catalog

    def test_the_mixin_patches_every_queued_task(self):
        """Each task that queue.py holds is patched, so a new one can't be missed."""
        self.assertEqual(set(self.catalog_tasks), set(QUEUED_TASKS))
        for name, task in queued_tasks_of(queue).items():
            with self.subTest(task=name):
                self.assertIs(task.delay, self.catalog_tasks[name].delay)

    def test_beat_task_keeps_its_name(self):
        """Celery Beat sends the scan by this name."""
        self.assertEqual(load.load_due_catalogs.name, f"{PREFIX}load_due_catalogs")

    def test_a_catalog_without_a_source_is_not_loaded(self):
        """A Catalog whose manifest lists its contents has nothing to load: nothing is queued, and why is logged."""
        catalog = self.new_catalog("test_catalog_queue_no_source")
        with patch.object(queue, "logger") as logger:
            self.assertFalse(queue.queue_load_catalog(catalog))
            logger.debug.assert_called_once()
        self.catalog_tasks["load_catalog_task"].delay.assert_not_called()

    def test_a_catalog_with_a_source_is_loaded(self):
        """A Catalog with a source is queued, by its id."""
        catalog = self.new_catalog("test_catalog_queue_source", source=SOURCE)
        self.assertTrue(queue.queue_load_catalog(catalog))
        self.catalog_tasks["load_catalog_task"].delay.assert_called_once_with(catalog.pk)

    def test_load_due_catalogs(self):
        """The scan queues the Catalogs with a source whose next load is due or unscheduled, and no others."""
        now = timezone.now()
        due = self.new_catalog("test_catalog_due", source=SOURCE, next_load_at=now - datetime.timedelta(minutes=1))
        unscheduled = self.new_catalog("test_catalog_unscheduled", source=SOURCE)
        self.new_catalog("test_catalog_later", source=SOURCE, next_load_at=now + datetime.timedelta(hours=1))
        self.new_catalog("test_catalog_listed", next_load_at=now - datetime.timedelta(minutes=1))
        count = load.load_due_catalogs()
        self.assertEqual(count, 2)
        queued = []
        for call in self.catalog_tasks["load_catalog_task"].delay.call_args_list:
            queued.append(call.args[0])
        self.assertEqual(sorted(queued), sorted([due.pk, unscheduled.pk]))

    def test_load_catalog_task(self):
        """The task loads the Catalog that it names, and answers None for one that doesn't exist."""
        catalog = self.new_catalog("test_catalog_task", source=SOURCE)
        with patch.object(load, "load_catalog", return_value=True) as load_catalog:
            self.assertTrue(load.load_catalog_task(catalog.pk))
        self.assertEqual(load_catalog.call_args.args[0].pk, catalog.pk)
        with patch.object(load, "logger") as logger:
            self.assertIsNone(load.load_catalog_task(-1))
            logger.warning.assert_called_once()
