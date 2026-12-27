"""
The repository's guard of smarter.lib: it neither imports nor names anything in smarter.apps (issues #1330, #1357).

smarter.lib is the framework that the apps are built on, so it sits below every app, the core apps included. Code
that needs an app belongs in the lowest app that owns all of its dependencies, and a lower layer reaches a higher one
through the registries in :mod:`smarter.apps.core.platform.sam.registry` and :mod:`smarter.apps.core.platform.services`.

The rule covers lib's tests too: a test of lib's code uses fixtures that need no app, e.g. Django's own models, and
a test of an app's code lives in that app. It covers ``if TYPE_CHECKING:`` imports as well, since lib needs none.
These tests parse the code. A string that names an app's model or module is refused like an import, except in
documentation and in lib's tests, which name apps to test the functions that take such a name.
"""

import ast
from pathlib import Path

from smarter.lib.unittest.base_classes import SmarterTestBase

from .layering import app_labels, named_in_strings

LIB_PACKAGE = Path(__file__).resolve().parent.parent / "lib"
"""The ``smarter.lib`` package's directory."""

SMARTER_PACKAGE = LIB_PACKAGE.parent
"""The ``smarter`` package's directory, against which a module's dotted name is computed."""

APPS_PACKAGE = "smarter.apps"
"""The package that smarter.lib may not import."""


def module_name(path: Path) -> str:
    """
    Return the dotted name of a module, e.g. ``smarter.lib.django.views`` for ``lib/django/views.py``.

    :param path: The module's file.
    :returns: Its dotted name. A package's ``__init__.py`` is the package itself.
    """
    relative = path.relative_to(SMARTER_PACKAGE.parent).with_suffix("")
    parts = list(relative.parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def absolute_module(node: ast.ImportFrom, importer: str, is_package: bool) -> str:
    """
    Return the module that a ``from ... import`` names, with a relative import resolved against its importer.

    :param node: The import statement.
    :param importer: The dotted name of the module that holds it.
    :param is_package: Whether the importer is a package's ``__init__.py``, whose own name is the base of ``.``.
    :returns: The dotted name, e.g. ``smarter.lib.django.models`` for ``from .models import X`` in a module of
        ``smarter.lib.django``.
    """
    if node.level == 0:
        return node.module or ""
    # "from .x import y" is relative to the importer's package: one dot is the package, each more is its parent.
    package_parts = importer.split(".")
    if not is_package:
        package_parts = package_parts[:-1]
    levels_up = node.level - 1
    base_parts = package_parts[: len(package_parts) - levels_up]
    if node.module:
        base_parts.append(node.module)
    return ".".join(base_parts)


def imported_modules(path: Path) -> list[tuple[int, str]]:
    """
    Return every module that a module imports, wherever the import is: at the top, in a function, or under.

    ``if TYPE_CHECKING:``.

    :param path: The module's file.
    :returns: The line and dotted name of each import.
    """
    importer = module_name(path)
    is_package = path.name == "__init__.py"
    tree = ast.parse(path.read_text(), filename=str(path))
    retval: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            retval.append((node.lineno, absolute_module(node, importer, is_package)))
        if isinstance(node, ast.Import):
            for alias in node.names:
                retval.append((node.lineno, alias.name))
    return retval


def is_apps_module(module: str) -> bool:
    """
    Return whether a dotted module name is ``smarter.apps`` or inside it.

    :param module: A module's dotted name.
    :returns: True for ``smarter.apps`` and its modules.
    """
    if module == APPS_PACKAGE:
        return True
    return module.startswith(APPS_PACKAGE + ".")


class TestLibLayering(SmarterTestBase):
    """Test that no module of smarter.lib, tests included, imports an app."""

    def test_lib_imports_no_app(self):
        """No module of smarter.lib imports from smarter.apps."""
        found = []
        for path in sorted(LIB_PACKAGE.rglob("*.py")):
            for line, module in imported_modules(path):
                if is_apps_module(module):
                    relative = path.relative_to(SMARTER_PACKAGE)
                    found.append(f"{relative}:{line} {module}")
        self.assertEqual(found, [], "smarter.lib imports an app:\n" + "\n".join(found))

    def test_lib_names_no_app(self):
        """No module of smarter.lib names a model or module of an app in a string."""
        labels = app_labels((APPS_PACKAGE,))
        found = []
        for path in sorted(LIB_PACKAGE.rglob("*.py")):
            relative = path.relative_to(SMARTER_PACKAGE)
            if "tests" in relative.parts:
                continue
            tree = ast.parse(path.read_text(), filename=str(path))
            for line, text in named_in_strings(tree, (APPS_PACKAGE,), labels):
                found.append(f"{relative}:{line} {text}")
        self.assertEqual(found, [], "smarter.lib names an app:\n" + "\n".join(found))

    def test_imports_are_found_everywhere(self):
        """An import is found at the top, in a function and under ``if TYPE_CHECKING:``, and a relative one is resolved."""
        source = (
            "from typing import TYPE_CHECKING\n"
            "if TYPE_CHECKING:\n"
            "    from smarter.apps.core.drf.models import SmarterAuthToken\n"
            "def f():\n"
            "    import smarter.apps.core.account.models\n"
            "from .models import TimestampedModel\n"
            "from .. import json\n"
        )
        tree = ast.parse(source)
        nodes = [node for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)]
        modules = [absolute_module(node, "smarter.lib.django.views", is_package=False) for node in nodes]
        self.assertIn("smarter.apps.core.drf.models", modules)
        self.assertIn("smarter.lib.django.models", modules)
        self.assertIn("smarter.lib", modules)
        imports = [alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names]
        self.assertEqual(imports, ["smarter.apps.core.account.models"])

    def test_module_name(self):
        """A module's dotted name comes from its path, and a package's ``__init__.py`` is the package."""
        self.assertEqual(module_name(LIB_PACKAGE / "django" / "views.py"), "smarter.lib.django.views")
        self.assertEqual(module_name(LIB_PACKAGE / "django" / "__init__.py"), "smarter.lib.django")

    def test_is_apps_module(self):
        """Smarter.apps and its modules are apps; smarter.lib and a name that only starts alike are not."""
        self.assertTrue(is_apps_module("smarter.apps"))
        self.assertTrue(is_apps_module("smarter.apps.core.account.models"))
        self.assertFalse(is_apps_module("smarter.lib.django"))
        self.assertFalse(is_apps_module("smarter.appsx"))
