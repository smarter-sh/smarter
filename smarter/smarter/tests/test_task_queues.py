"""
The repository's guard for ADR-030's rule 10 (issue #1098): every Celery task is queued from a ``tasks/queue.py``.

Each app's ``tests/test_tasks_queue.py`` checks the app itself, with
:class:`~smarter.lib.unittest.queued_tasks.QueueConventionTests`. These tests check what no app's tests can: the
modules of no app, e.g. ``smarter.lib``'s; an app that queues a task and has no queue module yet; a task that nothing
sends at all; and Celery Beat's schedule, which sends a task by its name.
"""

import importlib
from pathlib import Path

from celery import Task

from smarter.lib.unittest.base_classes import SmarterTestBase
from smarter.lib.unittest.queued_tasks import calls_that_queue, queued_tasks_of
from smarter.workers.celery import app

SMARTER_PACKAGE = Path(__file__).resolve().parent.parent
"""The ``smarter`` package's directory, which holds every app and ``smarter.lib``."""

NOTHING_SENDS = frozenset(
    {
        # llmtool: a plugin call's charge, which is not implemented yet.
        "smarter.apps.llmtool.tasks.create_plugin_charge",
        # vectorstore: a snapshot on request, which no request makes yet.
        "smarter.apps.vectorstore.tasks.snapshot_vectorstore",
    }
)
"""The tasks that no queue module queues and Celery Beat doesn't send: each one is waiting for its caller."""


def queue_module_paths() -> list[Path]:
    """
    Return every queue module in the repository.

    :returns: The path of each ``tasks/queue.py``, sorted.
    """
    paths = sorted(SMARTER_PACKAGE.rglob("tasks/queue.py"))
    return paths


def module_name(path: Path) -> str:
    """
    Return the dotted name of a module of the ``smarter`` package.

    :param path: The module's path.
    :returns: Its name, e.g. ``smarter.apps.llmtool.tasks.queue``.
    """
    relative = path.relative_to(SMARTER_PACKAGE.parent).with_suffix("")
    name = ".".join(relative.parts)
    return name


def smarter_tasks() -> dict[str, Task]:
    """
    Return every task that Celery registered for Smarter's code, by its Celery name.

    Celery imports the apps' tasks packages when a worker or Beat starts, not when a test imports the Celery app, so
    this imports them first, as a worker does.

    :returns: The tasks whose names start with ``smarter.``, which leaves out Celery's own, e.g. ``celery.chord``.
    """
    app.loader.import_default_modules()
    tasks = {}
    for name, task in app.tasks.items():
        if name.startswith("smarter."):
            tasks[name] = task
    return tasks


def beat_task_names() -> set[str]:
    """
    Return the Celery name of every task that Celery Beat's schedule sends.

    The schedule is restored afterwards, since importing :mod:`smarter.workers.celerybeat` sets it on the Celery app.

    :returns: The names.
    """
    saved_schedule = app.conf.beat_schedule
    saved_filename = app.conf.beat_schedule_filename
    try:
        module = importlib.import_module("smarter.workers.celerybeat")
        module = importlib.reload(module)
        schedule = module.app.conf.beat_schedule
        names = set()
        for entry in schedule.values():
            names.add(entry["task"])
    finally:
        app.conf.beat_schedule = saved_schedule
        app.conf.beat_schedule_filename = saved_filename
    return names


class TestTaskQueues(SmarterTestBase):
    """Every Celery task is queued by a function of a tasks/queue.py, or sent by Celery Beat, and by nothing else."""

    def test_nothing_queues_outside_a_queue_module(self):
        """No module outside a tasks/queue.py, the tests and the migrations calls .delay() or .apply_async()."""
        allowed = set(queue_module_paths())
        offenders = calls_that_queue(SMARTER_PACKAGE, allowed, SMARTER_PACKAGE)
        self.assertEqual(offenders, [], "Queue the task with a queue_* function of its app's tasks/queue.py.")

    def test_every_task_is_queued_or_scheduled(self):
        """Each task is held by a queue module or sent by Celery Beat, except the few that are waiting for a caller."""
        queued = set()
        for path in queue_module_paths():
            module = importlib.import_module(module_name(path))
            for task in queued_tasks_of(module).values():
                queued.add(task.name)
        scheduled = beat_task_names()
        unsent = set(smarter_tasks()) - queued - scheduled
        self.assertEqual(unsent, set(NOTHING_SENDS))

    def test_beat_sends_tasks_that_exist(self):
        """Each of Beat's entries names a registered task, since a typo, or a task that moved, is silently dropped."""
        registered = set(smarter_tasks())
        missing = beat_task_names() - registered
        self.assertEqual(missing, set())

    def test_every_task_is_named_in_its_tasks_package(self):
        """
        Each task's Celery name is in its app's tasks package, and ends with its function's name.

        E.g. ``smarter.apps.llmtool.tasks.run_tool_call``, defined in ``smarter.apps.llmtool.tasks.tool_calls``, or
        ``smarter.apps.llmclient.tasks.verify_domain.verify_domain``. A task named that way can move within the
        package and keep its name, which Beat's schedule and the messages waiting in Redis use.
        """
        for name, task in smarter_tasks().items():
            with self.subTest(task=name):
                prefix, function = name.rsplit(".", 1)
                self.assertIn("tasks", prefix.split("."), f"{name} isn't named in a tasks package.")
                self.assertTrue(task.__module__.startswith(prefix), f"{name} isn't defined in {prefix}.")
                self.assertEqual(task.run.__name__, function)

    def test_every_queue_module_has_its_guard_tests(self):
        """Each app with a queue module has a test module that mixes in QueueConventionTests, e.g. test_tasks_queue.py."""
        for path in queue_module_paths():
            app_directory = path.parent.parent
            guards = []
            for test_module in sorted((app_directory / "tests").rglob("test_*.py")):
                text = test_module.read_text(encoding="utf-8")
                if "QueueConventionTests" in text:
                    guards.append(test_module)
            with self.subTest(app=str(app_directory.relative_to(SMARTER_PACKAGE))):
                self.assertNotEqual(guards, [], "Add tests/test_tasks_queue.py, with QueueConventionTests.")
