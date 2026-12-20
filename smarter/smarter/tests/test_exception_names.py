"""
Every exception class's name ends in ``Error`` or ``Exception`` (PEP 8, issue #1113).

An exception that is an error ends in ``Error``, as the standard library's do, e.g. ``ValueError``. A base class of a
family of errors may end in ``Exception`` instead, e.g. ``SmarterException``. The few exceptions that are control
flow rather than errors keep a name that says what they mean, and :data:`CONTROL_FLOW` lists each with its reason.
"""

import ast
from pathlib import Path

from smarter.lib.unittest.base_classes import SmarterTestBase

SMARTER_PACKAGE = Path(__file__).resolve().parent.parent
"""The ``smarter`` package's directory, which holds every app and ``smarter.lib``."""

SUFFIXES = ("Error", "Exception", "Warning")
"""The endings of an exception's name.

A warning is an exception too, and ends in ``Warning``.
"""

ROOTS = frozenset({"BaseException", "Exception"})
"""The built-in bases whose names have none of the :data:`SUFFIXES`."""

CONTROL_FLOW = {
    "DryRunRollback": "account's user merge raises it to roll a dry run's transaction back on purpose.",
    "InterviewTurn": "the provider's chat raises it to answer with an Interview's step instead of the LLM.",
    "JournalSourceNotReady": "a journal entry's source row isn't written yet, so the task waits and tries again.",
    "PromptCacheHit": "the provider's chat raises it to answer from the prompt cache instead of the LLM.",
    "_ErrorResult": "the tool-result cache raises it inside the cached function, so that an error isn't stored.",
    "_UncachedVerdict": "the MCP definition screening raises it inside the cached function, so that a verdict a "
    "Guardrail failed to reach isn't stored.",
    "_PromptResponseNotCached": "the prompt cache's lookup raises it on a miss, so that the miss isn't stored.",
}
"""The exceptions that aren't errors, by name, and why: they keep a name that says what they mean."""


def base_names(node: ast.ClassDef) -> list[str]:
    """
    Return the names of a class's bases, without their modules.

    :param node: The class.
    :returns: E.g. ``["SmarterException"]`` for ``class X(exceptions.SmarterException)``.
    """
    names = []
    for base in node.bases:
        if isinstance(base, ast.Name):
            names.append(base.id)
        elif isinstance(base, ast.Attribute):
            names.append(base.attr)
    return names


def class_definitions() -> list[tuple[str, str, list[str]]]:
    """
    Return every class that the ``smarter`` package defines, outside the migrations.

    A migration is a module directly in a ``migrations`` package. A package inside it, e.g. the account app's
    ``migrations/utils``, holds code that migrations run, whose classes are checked like any other.

    :returns: The ``path:line``, the name and the bases' names of each class.
    """
    classes = []
    for path in sorted(SMARTER_PACKAGE.rglob("*.py")):
        if path.parent.name == "migrations":
            continue
        text = path.read_text(encoding="utf-8")
        tree = ast.parse(text, filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                location = f"{path.relative_to(SMARTER_PACKAGE)}:{node.lineno}"
                classes.append((location, node.name, base_names(node)))
    return classes


def is_exception_name(name: str) -> bool:
    """
    Return whether a name says that its class is an exception.

    :param name: A class's name.
    :returns: True if it ends in one of the :data:`SUFFIXES`, or is a built-in root such as ``Exception``.
    """
    if name in ROOTS:
        return True
    return name.endswith(SUFFIXES)


def subclasses_of(classes: list[tuple[str, str, list[str]]], exceptions: set[str]) -> set[str]:
    """
    Return the classes whose bases include one of the exceptions, found until no more are found.

    :param classes: The package's classes, as :func:`class_definitions` returns them.
    :param exceptions: The names of the classes known to be exceptions so far.
    :returns: Those names, and the names of every class derived from one of them.
    """
    found = set(exceptions)
    found_more = True
    while found_more:
        found_more = False
        for _location, name, bases in classes:
            if name in found:
                continue
            if set(bases) & found:
                found.add(name)
                found_more = True
    return found


def exception_classes() -> list[tuple[str, str]]:
    """
    Return every exception class that the ``smarter`` package defines.

    A class is an exception when one of its bases is: a base whose name says so, e.g. ``ValueError`` or DRF's
    ``APIException``, or a class of the package that is one, e.g. ``ProxyInactiveError(ProxyError)``.

    :returns: The ``path:line`` and the name of each.
    """
    classes = class_definitions()
    named = set()
    for _location, name, bases in classes:
        for base in bases:
            if is_exception_name(base):
                named.add(name)
    exceptions = subclasses_of(classes, named)
    retval = []
    for location, name, _bases in classes:
        if name in exceptions:
            retval.append((location, name))
    return retval


class TestExceptionNames(SmarterTestBase):
    """Every exception class's name says that it is one."""

    def test_every_exception_ends_in_error_or_exception(self):
        """An exception's name ends in Error, or Exception for a base class, unless it is control flow."""
        offenders = []
        for location, name in exception_classes():
            if name.endswith(SUFFIXES):
                continue
            if name in CONTROL_FLOW:
                continue
            offenders.append(f"{location} {name}")
        self.assertEqual(offenders, [], "End the exception's name in Error, or list it in CONTROL_FLOW with why.")

    def test_control_flow_exceptions_exist(self):
        """Each control-flow exception is still an exception that the package defines, and keeps its reason."""
        names = set()
        for _location, name in exception_classes():
            names.add(name)
        for name, reason in CONTROL_FLOW.items():
            with self.subTest(exception=name):
                self.assertIn(name, names)
                self.assertTrue(reason)

    def test_exception_classes_finds_subclasses_of_the_package_s_own_exceptions(self):
        """A subclass of the package's exception is found, though its own base's name says nothing."""
        names = set()
        for _location, name in exception_classes():
            names.add(name)
        self.assertIn("SAMBrokerNotFoundError", names)
        self.assertIn("ProxyInactiveError", names)
        self.assertNotIn("SmarterTestBase", names)
