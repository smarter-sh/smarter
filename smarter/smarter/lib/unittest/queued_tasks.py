"""
Prevent unit tests from queueing Celery tasks, and verify how an app queues its tasks (ADR-030, rule 10).

Celery isn't in eager mode during tests, so ``.delay()`` would send a task to a worker, which has valid credentials.
Each app queues its tasks exclusively in its ``tasks/queue.py`` module. :class:`QueuedTasksPatcher` patches the methods
of the tasks in that module, and records the calls. Because it patches the task objects, it intercepts calls from any
module.

Each app provides a mixin that applies the patcher to a test class, e.g.
:class:`smarter.apps.frontoffice.llmclient.tests.base_classes.TestLLMClientQueuedTasksMixin`.
:class:`QueueConventionTests` contains the tests of the convention.
"""

import ast
import unittest
from collections.abc import Collection
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, Optional, Union
from unittest.mock import AsyncMock, MagicMock, patch

from celery import Task

from smarter.lib.typing import SmarterDictType

if TYPE_CHECKING:
    from unittest.mock import _patch

    _ConventionTestsBase = unittest.TestCase
else:
    # a mixin, not a test case: unittest would otherwise run its tests alone, without an app to check.
    _ConventionTestsBase = object


def queued_tasks_of(queue_module: ModuleType) -> dict[str, Task]:
    """
    Return the Celery tasks in the queue module of an app.

    :param queue_module: The ``tasks/queue.py`` module, e.g. :mod:`smarter.apps.frontoffice.llmclient.tasks.queue`.
    :returns: The tasks, keyed by the name of their function.
    """
    tasks = {}
    for name, value in vars(queue_module).items():
        if isinstance(value, Task):
            tasks[name] = value
    return tasks


def queued_calls(stand_in: MagicMock) -> list[SmarterDictType]:
    """
    Return the keyword arguments of each recorded call of ``delay`` and ``apply_async``.

    :param stand_in: The mock of the task, from :attr:`QueuedTasksPatcher.stand_ins`.
    :returns: The keyword arguments of the task for each call. Calls of ``delay`` precede those of ``apply_async``.
    """
    calls = []
    for call in stand_in.delay.call_args_list:
        calls.append(dict(call.kwargs))
    for call in stand_in.apply_async.call_args_list:
        task_kwargs = call.kwargs.get("kwargs") or {}
        calls.append(dict(task_kwargs))
    return calls


class QueuedTasksPatcher:
    """
    Replace ``delay`` and ``apply_async`` of an app's tasks with mocks.

    :param queue_module: The ``tasks/queue.py`` module of the app.
    """

    def __init__(self, queue_module: ModuleType) -> None:
        self.queue_module = queue_module
        self.stand_ins: dict[str, MagicMock] = {}
        """A stand-in per task, by its function's name, whose ``delay`` and ``apply_async`` record the calls."""
        self._patchers: list["_patch[Union[MagicMock, AsyncMock]]"] = []

    def start(self) -> dict[str, MagicMock]:
        """
        Patch the tasks.

        :returns: The mock of each task, keyed by the name of its function.
        """
        for name, task in queued_tasks_of(self.queue_module).items():
            stand_in = MagicMock(name=name)
            for method in ("delay", "apply_async"):
                method_mock = getattr(stand_in, method)
                patcher = patch.object(task, method, method_mock)
                patcher.start()
                self._patchers.append(patcher)
            self.stand_ins[name] = stand_in
        return self.stand_ins

    def stop(self) -> None:
        """Restore the tasks."""
        for patcher in reversed(self._patchers):
            patcher.stop()
        self._patchers = []

    def forget(self) -> None:
        """Reset the recorded calls."""
        for stand_in in self.stand_ins.values():
            stand_in.reset_mock()

    def run(self, *names: str) -> int:
        """
        Execute the recorded ``delay`` calls of the given tasks synchronously, then reset them.

        This allows a test to verify the effects of a queued task, e.g. with
        ``self._prompt_tasks_patcher.run("save_content_choice")``.

        :param names: The names of the task functions, in the order in which to execute them.
        :returns: The number of executed calls.
        """
        tasks = queued_tasks_of(self.queue_module)
        count = 0
        for name in names:
            task = tasks[name]
            stand_in = self.stand_ins[name]
            for call in stand_in.delay.call_args_list:
                # Task.run is the task's own function, without Celery.
                task.run(*call.args, **call.kwargs)
                count += 1
            stand_in.reset_mock()
        return count


QUEUE_METHODS = ("delay", "apply_async")
"""The methods of a Celery task that queue it."""

QUEUE_FUNCTIONS = ("delay_through_breaker",)
"""
The functions that queue the task in their first argument.

See :func:`smarter.lib.celery_conf.publish.delay_through_breaker`.
"""


def registered_task_functions(task_name_prefix: str, tasks_package: Optional[str] = None) -> list[str]:
    """
    Return the function names of the registered Celery tasks with a given prefix.

    Tasks retain their names when they are moved to another app, so tasks of different apps can have the same prefix.
    Use ``tasks_package`` to select those of one app.

    :param task_name_prefix: The prefix of the task names, e.g. ``smarter.apps.llmclient.tasks.``.
    :param tasks_package: The package that defines the tasks, e.g. ``smarter.apps.frontoffice.llmclient.tasks``, or None
        for all packages.
    :returns: The function names, sorted.
    """
    # pylint: disable=import-outside-toplevel
    from smarter.workers.celery import app

    names = []
    for registered_name, task in app.tasks.items():
        if not registered_name.startswith(task_name_prefix):
            continue
        if tasks_package is not None:
            # a task's run is the function that the @app.task decorator wrapped, so its __module__ is where it is defined.
            module_name = getattr(task.run, "__module__", "") or ""
            if module_name != tasks_package and not module_name.startswith(tasks_package + "."):
                continue
        function_name = registered_name.rsplit(".", 1)[-1]
        names.append(function_name)
    return sorted(names)


def queueing_calls(path: Path) -> list[tuple[int, str]]:
    """
    Return the calls in a module that queue a Celery task.

    These are calls of ``<task>.delay()`` and ``<task>.apply_async()``, and of the :data:`QUEUE_FUNCTIONS`. The source
    code is parsed, so occurrences in comments and docstrings are ignored. References to the methods, such as
    ``partial(task.delay)``, aren't detected.

    :param path: The path of the module.
    :returns: A tuple of line number and task expression for each call, e.g. ``(42, "deploy_default_api")``.
    """
    text = path.read_text(encoding="utf-8")
    tree = ast.parse(text, filename=str(path))
    calls = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        function = node.func
        if isinstance(function, ast.Attribute) and function.attr in QUEUE_METHODS:
            task = ast.unparse(function.value)
            calls.append((node.lineno, task))
            continue
        if isinstance(function, ast.Name) and function.id in QUEUE_FUNCTIONS and node.args:
            task = ast.unparse(node.args[0])
            calls.append((node.lineno, task))
    calls.sort()
    return calls


def calls_that_queue(
    directory: Path,
    allowed: Collection[Path],
    root: Path,
    task_names: Optional[Collection[str]] = None,
) -> list[str]:
    """
    Return the calls that queue a Celery task in the modules of a directory.

    Tests and migrations are excluded.

    :param directory: The directory, e.g. that of an app.
    :param allowed: The paths of modules to exclude, e.g. the queue modules.
    :param root: The directory to which the returned paths are relative.
    :param task_names: The function names of the tasks to search for, or None for all tasks.
    :returns: The calls, e.g. ``apps/frontoffice/llmclient/receivers.py:71 deploy_default_api``.
    """
    found = []
    for path in sorted(directory.rglob("*.py")):
        if path in allowed:
            continue
        parts = path.relative_to(directory).parts
        if "tests" in parts or "migrations" in parts:
            continue
        for number, task in queueing_calls(path):
            name = task.rsplit(".", 1)[-1]
            if task_names is not None and name not in task_names:
                continue
            relative = path.relative_to(root)
            found.append(f"{relative}:{number} {task}")
    return found


class QueueConventionTests(_ConventionTestsBase):
    """
    Verify that the tasks of an app are queued exclusively by its ``tasks/queue.py`` module (ADR-030, rule 10).

    Use the mixin with a subclass of :class:`~smarter.lib.unittest.base_classes.SmarterTestBase`, and set the class
    attributes.
    """

    queue_module: ModuleType
    """The ``tasks/queue.py`` module of the app."""
    tasks_package: ModuleType
    """The ``tasks`` package of the app."""
    task_name_prefix: str
    """The prefix of the Celery names of the app's tasks, including the trailing period."""
    queued_task_names: dict[str, str]
    """The Celery name of each task in the queue module, keyed by the name of its function."""
    not_queued: frozenset[str] = frozenset()
    """The function names of the tasks without a queue function, e.g. those that only Celery Beat sends."""

    def app_directory(self) -> Path:
        """
        Return the directory of the app.

        :returns: The path.
        """
        queue_path = Path(self.queue_module.__file__ or "").resolve()
        directory = queue_path.parent.parent
        return directory

    def smarter_package(self) -> Path:
        """
        Return the directory of the ``smarter`` package.

        :returns: The path.
        """
        # pylint: disable=import-outside-toplevel
        import smarter

        directory = Path(smarter.__file__ or "").resolve().parent
        return directory

    def test_task_names_are_kept(self):
        """Each queued task keeps the Celery name that messages already waiting in Redis use."""
        for attribute, name in self.queued_task_names.items():
            with self.subTest(task=attribute):
                task = getattr(self.queue_module, attribute)
                self.assertEqual(task.name, name)

    def test_every_queued_task_has_a_queue_function(self):
        """Each of the app's registered tasks is held by queue.py, except those that nothing queues."""
        registered = set(registered_task_functions(self.task_name_prefix, self.tasks_package.__name__))
        self.assertEqual(registered - set(self.not_queued), set(self.queued_task_names))

    def test_nothing_in_the_app_queues_outside_queue_py(self):
        """No module of the app, its tasks included, calls .delay() or .apply_async(), except queue.py."""
        queue_path = Path(self.queue_module.__file__ or "").resolve()
        offenders = calls_that_queue(self.app_directory(), {queue_path}, self.smarter_package())
        self.assertEqual(offenders, [], f"Queue the task with a function of {self.queue_module.__name__}.")

    def test_no_other_app_queues_its_tasks(self):
        """No module of another app calls .delay() or .apply_async() on one of the app's tasks."""
        task_names = registered_task_functions(self.task_name_prefix, self.tasks_package.__name__)
        self.assertGreaterEqual(len(task_names), 1)
        queue_path = Path(self.queue_module.__file__ or "").resolve()
        offenders = calls_that_queue(self.smarter_package(), {queue_path}, self.smarter_package(), task_names)
        self.assertEqual(offenders, [], f"Queue the task with a function of {self.queue_module.__name__}.")

    def test_the_package_exports_no_task(self):
        """The tasks package exports the queue functions, never a task, so that nothing is tempted to call .delay()."""
        task_names = set(registered_task_functions(self.task_name_prefix, self.tasks_package.__name__))
        exported = set(self.tasks_package.__all__)
        self.assertEqual(exported & task_names, set())
        for name in self.queue_module.__all__:
            with self.subTest(function=name):
                self.assertIn(name, exported)


__all__ = [
    "QUEUE_FUNCTIONS",
    "QUEUE_METHODS",
    "QueueConventionTests",
    "QueuedTasksPatcher",
    "calls_that_queue",
    "queueing_calls",
    "queued_calls",
    "queued_tasks_of",
    "registered_task_functions",
]
