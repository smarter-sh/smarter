"""
A test mixin that calls each signal receiver of a module with mock arguments.

The test detects receivers that raise an exception. Celery tasks are mocked, so none are queued.
"""

import inspect
from types import ModuleType
from typing import Callable, Iterator
from unittest.mock import MagicMock, patch

from smarter.lib.typing import SmarterDictType


class ReceiversTestMixin:
    """
    Test the signal receivers of a module with mock arguments.

    Use the mixin with a subclass of :class:`unittest.TestCase`.
    """

    receivers_module: ModuleType
    """The module that defines the receivers."""
    skip: tuple[str, ...] = ()
    """The names of receivers to exclude, e.g. those that write to the database."""

    def setUp(self) -> None:
        """Patch the Celery tasks in the module, and ``Task.apply_async``, for the duration of the test."""
        super().setUp()  # type: ignore[misc]
        # no receiver may queue a task, however it imports it.
        patcher = patch("celery.app.task.Task.apply_async")
        patcher.start()
        self.addCleanup(patcher.stop)  # type: ignore[attr-defined]
        for name, obj in inspect.getmembers(self.receivers_module):
            if hasattr(obj, "delay") and hasattr(obj, "apply_async"):
                patcher = patch.object(self.receivers_module, name)
                patcher.start()
                self.addCleanup(patcher.stop)  # type: ignore[attr-defined]

    def receivers(self) -> Iterator[tuple[str, Callable]]:
        """
        Yield the receivers that the module defines.

        A receiver is a function whose first parameter is ``sender``. Those in ``skip`` are excluded.

        :returns: An iterator of tuples of name and function.
        """
        for name, function in inspect.getmembers(self.receivers_module, inspect.isfunction):
            if function.__module__ != self.receivers_module.__name__ or name in self.skip:
                continue
            parameters = list(inspect.signature(function).parameters)
            if parameters and parameters[0] == "sender":
                yield name, function

    def mock_arguments(self, function: Callable) -> SmarterDictType:
        """
        Return the keyword arguments for a receiver, except ``sender``.

        :param function: The receiver.
        :returns: True for ``created``, and a :class:`~unittest.mock.MagicMock` for every other parameter.
        """
        arguments = {}
        for name, parameter in inspect.signature(function).parameters.items():
            if name == "sender" or parameter.kind in (parameter.VAR_KEYWORD, parameter.VAR_POSITIONAL):
                continue
            if name == "created":
                arguments[name] = True
            else:
                arguments[name] = MagicMock()
        return arguments

    class Sender:
        """The sender of the signals."""

    sender = Sender

    def test_receivers(self):
        """Each receiver runs with mock arguments, and with ``created`` False when it takes it."""
        receivers = list(self.receivers())
        self.assertTrue(receivers)  # type: ignore[attr-defined]
        for name, function in receivers:
            with self.subTest(receiver=name):  # type: ignore[attr-defined]
                arguments = self.mock_arguments(function)
                function(sender=self.sender, **arguments)
                if "created" in arguments:
                    function(sender=self.sender, **{**arguments, "created": False})
