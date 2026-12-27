"""
The repository's guard of the core apps' layers: an app neither imports nor names anything in a layer above its own.

The core apps form five layers, and an app imports only from its own layer and the layers below it:

1. annotation, docs, infrastructure, journal and platform, which never import the account app;
2. account: identity and tenancy;
3. manifest: the SAM engine, the base classes of every kind's manifest models and broker;
4. identity: the SAM kinds of the account app's models, Account, User and Budget;
5. everything else: drf, secret and customdomain, then the back-office apps, then the front-office apps.

When a lower app needs something that a higher one does, the higher app provides it, through the registries in
:mod:`smarter.apps.core.platform.sam.registry` (the brokers and models of the SAM kinds) and
:mod:`smarter.apps.core.platform.services` (any other function). A string that names a higher app's model, e.g.
``"provider.Provider"``, or a module of one, is a dependency too, and is refused like an import.

The admin site is the one exception. Its rules are the account's, so it lives in
:mod:`smarter.apps.core.account.admin.site`, and every app registers its models on it, the lower apps included:
their ``admin.py`` may import that module. Django imports every ``admin.py`` once all the apps are loaded.

These tests parse the code, so an import inside ``if TYPE_CHECKING:``, which only type checkers read, doesn't count.
The apps' own tests may import anything.
"""

import ast
from pathlib import Path

from smarter.lib.unittest.base_classes import SmarterTestBase

from .layering import app_labels, is_inside, named_in_strings

APPS_PACKAGE = Path(__file__).resolve().parent.parent / "apps"
"""The ``smarter.apps`` package's directory."""

LOWER_APPS = ("annotation", "docs", "infrastructure", "journal", "platform")
"""The core apps below the account app."""

ACCOUNT_APP = "smarter.apps.core.account"
"""The account app's dotted name."""

ADMIN_SITE_MODULE = "smarter.apps.core.account.admin.site"
"""The admin site's module, which a lower app's ``admin.py`` may import."""

MANIFEST_APP = "smarter.apps.core.manifest"
"""The SAM engine's app, the layer above the account app."""

IDENTITY_APP = "smarter.apps.core.identity"
"""The app of the account app's SAM kinds, the layer above the SAM engine."""

TOP_LAYER = (
    "smarter.apps.core.customdomain",
    "smarter.apps.core.drf",
    "smarter.apps.core.secret",
    "smarter.apps.backoffice",
    "smarter.apps.frontoffice",
)
"""The apps of the top layer, above the identity app."""

ABOVE_ACCOUNT = (MANIFEST_APP, IDENTITY_APP) + TOP_LAYER
"""The apps above the account app."""


def is_type_checking_block(node: ast.AST) -> bool:
    """
    Return whether a statement is ``if TYPE_CHECKING:``, whose imports only type checkers read.

    :param node: A statement.
    :returns: True if it is that ``if`` statement.
    """
    if not isinstance(node, ast.If):
        return False
    test = node.test
    if isinstance(test, ast.Name):
        return test.id == "TYPE_CHECKING"
    if isinstance(test, ast.Attribute):
        return test.attr == "TYPE_CHECKING"
    return False


def imported_modules(tree: ast.AST) -> list[tuple[int, str]]:
    """
    Return every module that a module's code imports, at its top or inside a function.

    The imports inside ``if TYPE_CHECKING:`` are left out.

    :param tree: The module's syntax tree.
    :returns: The line and dotted name of each import, e.g. ``(12, "smarter.apps.core.account.models")``.
    """
    retval: list[tuple[int, str]] = []
    for node in ast.iter_child_nodes(tree):
        if is_type_checking_block(node):
            continue
        if isinstance(node, ast.ImportFrom):
            # a relative import, e.g. "from .models import X", stays inside its own package.
            if node.level == 0 and node.module is not None:
                retval.append((node.lineno, node.module))
            continue
        if isinstance(node, ast.Import):
            for alias in node.names:
                retval.append((node.lineno, alias.name))
            continue
        retval.extend(imported_modules(node))
    return retval


def app_modules(app_path: Path) -> list[Path]:
    """
    Return the modules of an app's code: everything but its tests and migrations.

    :param app_path: The app's directory.
    :returns: The path of each module, sorted.
    """
    retval = []
    for path in sorted(app_path.rglob("*.py")):
        relative_parts = path.relative_to(app_path).parts
        if "tests" in relative_parts:
            continue
        if "migrations" in relative_parts:
            continue
        retval.append(path)
    return retval


def imports_of(app_path: Path, packages: tuple[str, ...]) -> list[str]:
    """
    Return an app's imports of some packages, as ``<file>:<line> <module>``.

    :param app_path: The app's directory.
    :param packages: The packages to look for.
    :returns: Each import of one of them, by its file and line.
    """
    retval = []
    for path in app_modules(app_path):
        tree = ast.parse(path.read_text(), filename=str(path))
        for line, module in imported_modules(tree):
            if not is_inside(module, packages):
                continue
            if path.name == "admin.py" and module == ADMIN_SITE_MODULE:
                continue
            relative = path.relative_to(APPS_PACKAGE)
            retval.append(f"{relative}:{line} {module}")
    return retval


def names_of(app_path: Path, packages: tuple[str, ...]) -> list[str]:
    """
    Return the strings in an app's code that name a model or module of some packages, as ``<file>:<line> <text>``.

    :param app_path: The app's directory.
    :param packages: The packages to look for.
    :returns: Each string, by its file and line.
    """
    labels = app_labels(packages)
    retval = []
    for path in app_modules(app_path):
        tree = ast.parse(path.read_text(), filename=str(path))
        relative = path.relative_to(APPS_PACKAGE)
        for line, text in named_in_strings(tree, packages, labels):
            retval.append(f"{relative}:{line} {text}")
    return retval


class TestCoreLayering(SmarterTestBase):
    """Test that each core layer imports nothing from the layers above it."""

    def test_account_imports_nothing_above_it(self):
        """The account app imports no back-office or front-office app, and no core app built on it."""
        account_path = APPS_PACKAGE / "core" / "account"
        found = imports_of(account_path, ABOVE_ACCOUNT)
        self.assertEqual(found, [], "The account app imports an app above it:\n" + "\n".join(found))

    def test_manifest_imports_nothing_above_it(self):
        """The SAM engine imports no kind: neither the identity app nor any app of the top layer."""
        manifest_path = APPS_PACKAGE / "core" / "manifest"
        found = imports_of(manifest_path, (IDENTITY_APP,) + TOP_LAYER)
        self.assertEqual(found, [], "The manifest app imports an app above it:\n" + "\n".join(found))

    def test_identity_imports_nothing_above_it(self):
        """The identity app imports no app of the top layer."""
        identity_path = APPS_PACKAGE / "core" / "identity"
        found = imports_of(identity_path, TOP_LAYER)
        self.assertEqual(found, [], "The identity app imports an app above it:\n" + "\n".join(found))

    def test_lower_apps_do_not_import_account(self):
        """The apps below the account app import neither it nor the core apps built on it."""
        forbidden = (ACCOUNT_APP, MANIFEST_APP, IDENTITY_APP) + TOP_LAYER[:3]
        for app in LOWER_APPS:
            with self.subTest(app=app):
                app_path = APPS_PACKAGE / "core" / app
                found = imports_of(app_path, forbidden)
                self.assertEqual(
                    found, [], f"The {app} app imports the account app or one above it:\n" + "\n".join(found)
                )

    def test_no_core_app_names_an_app_above_it(self):
        """No core app names a model or module of a higher app in a string."""
        higher_apps: dict[str, tuple[str, ...]] = {
            "account": ABOVE_ACCOUNT,
            "manifest": (IDENTITY_APP,) + TOP_LAYER,
            "identity": TOP_LAYER,
        }
        for app in LOWER_APPS:
            higher_apps[app] = (ACCOUNT_APP,) + ABOVE_ACCOUNT
        for app in ("customdomain", "drf", "secret"):
            higher_apps[app] = ("smarter.apps.backoffice", "smarter.apps.frontoffice")
        for app, packages in higher_apps.items():
            with self.subTest(app=app):
                found = names_of(APPS_PACKAGE / "core" / app, packages)
                self.assertEqual(found, [], f"The {app} app names an app above it:\n" + "\n".join(found))

    def test_a_named_model_or_module_is_found(self):
        """A model's label, the arguments of ``get_model()`` and a dotted path are found; documentation is not."""
        source = (
            '"""Uses provider.Provider."""\n'
            'connect("Secret", "provider.Provider", "secret.Secret")\n'
            'model = apps.get_model("provider", "Provider")\n'
            'PATH = "smarter.apps.backoffice.provider.models"\n'
            '"""See smarter.apps.backoffice.provider."""\n'
        )
        found = named_in_strings(ast.parse(source), ("smarter.apps.backoffice",), {"provider"})
        expected = [(2, "provider.Provider"), (3, "provider.Provider"), (4, "smarter.apps.backoffice.provider.models")]
        self.assertEqual(sorted(found), expected)

    def test_app_labels(self):
        """The labels of a package's installed apps, and of no other."""
        labels = app_labels(("smarter.apps.backoffice",))
        self.assertIn("provider", labels)
        self.assertNotIn("account", labels)

    def test_imported_modules_skips_type_checking(self):
        """An import inside ``if TYPE_CHECKING:`` is left out, and one inside a function is found."""
        source = (
            "from typing import TYPE_CHECKING\n"
            "if TYPE_CHECKING:\n"
            "    from smarter.apps.core.drf.models import SmarterAuthToken\n"
            "def f():\n"
            "    from smarter.apps.core.account.models import Account\n"
        )
        tree = ast.parse(source)
        modules = [module for _, module in imported_modules(tree)]
        self.assertEqual(modules, ["typing", "smarter.apps.core.account.models"])

    def test_admin_site_is_allowed_only_in_admin_modules(self):
        """A lower app's ``admin.py`` may import the admin site; no other module may."""
        self.assertTrue(is_inside(ADMIN_SITE_MODULE, (ACCOUNT_APP,)))
        journal_path = APPS_PACKAGE / "core" / "journal"
        admin_source = (journal_path / "admin.py").read_text()
        self.assertIn(ADMIN_SITE_MODULE, admin_source)
        self.assertEqual(imports_of(journal_path, (ACCOUNT_APP,)), [])
