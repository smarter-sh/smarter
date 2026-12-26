"""
Test that the harness imports no toolkit's app (ADR-050), and no front-office app (ADR-056).

The harness asks the prompt's toolkits about their functions through the toolkit protocol, and its loaders live in the
toolkits' own apps, so no module of the harness needs a toolkit's class or its app. The test reads every module's
imports, those inside functions too, without running it.
"""

import ast
from pathlib import Path

from django.utils.module_loading import import_string

from smarter.apps.backoffice.harness.base.interviews import (
    INTERVIEW_LOADER,
)
from smarter.apps.frontoffice.interview.runner import load_runner
from smarter.lib.unittest.base_classes import SmarterTestBase

HARNESS = Path(__file__).resolve().parents[1]
"""The harness's app."""

BACKOFFICE = HARNESS.parent
"""The folder of the back-office apps."""

APPS_BELOW = ("provider", "llmtool", "guardrail", "visitor", "mcpclient", "mcpserver", "vectorsearch", "vectorstore")
"""The back-office apps that the harness uses, and that never import it."""

TOOLKIT_APPS = (
    "smarter.apps.backoffice.mcpclient",
    "smarter.apps.backoffice.vectorsearch",
    "smarter.apps.backoffice.visitor.memories.toolkit",
    "smarter.apps.backoffice.visitor.memories.toolkit_loader",
    "smarter.apps.frontoffice.interview.llm.cart",
)
"""Apps, and modules, that only a toolkit's loader may import."""

ALLOWED_TOOLKIT_MODULES = (
    "smarter.apps.backoffice.llmtool.toolkit",
    "smarter.apps.backoffice.llmtool.toolkit_loaders",
    "smarter.apps.backoffice.llmtool.plugin.toolkit",
)
"""The toolkit protocol, the list of loaders, and the plugins' toolkit, which the harness builds for the prompt."""

ALLOWED_TOOLKIT_NAMES = ("Toolkit", "PluginToolkit")
"""The only toolkit classes that the harness may name."""


def imports_of(path: Path) -> list[tuple[str, str]]:
    """
    Return the imports of a module, as (module, name) pairs.

    :param path: The module's file.
    :returns: For ``from a.b import c``, ``("a.b", "c")``, and for ``import a.b``, ``("a.b", "")``. Relative imports
        are left out: they stay inside the harness.
    """
    tree = ast.parse(path.read_text())
    imports = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if node.level > 0 or node.module is None:
                continue
            for alias in node.names:
                imports.append((node.module, alias.name))
        elif isinstance(node, ast.Import):
            for alias in node.names:
                imports.append((alias.name, ""))
    return imports


def is_toolkit_import(module: str, name: str) -> bool:
    """
    Return whether an import reaches a toolkit's app, or names a toolkit class.

    :param module: The imported module.
    :param name: The name imported from it, or empty for ``import module``.
    :returns: True if the harness may not import it.
    """
    if module in ALLOWED_TOOLKIT_MODULES:
        return name.endswith("Toolkit") and name not in ALLOWED_TOOLKIT_NAMES
    for app in TOOLKIT_APPS:
        if module == app or module.startswith(f"{app}."):
            return True
    if module.endswith(".toolkit") or module.endswith(".toolkit_loader"):
        return True
    return name.endswith("Toolkit") and name not in ALLOWED_TOOLKIT_NAMES


def modules_of(app: Path) -> list[Path]:
    """
    Return the modules of an app, without its tests.

    :param app: The app's folder.
    :returns: Their files, sorted.
    """
    modules = []
    for path in sorted(app.rglob("*.py")):
        if "tests" in path.parts:
            continue
        modules.append(path)
    return modules


class TestHarnessImports(SmarterTestBase):
    """Test that the harness reaches the toolkits only through the toolkit protocol."""

    def harness_modules(self) -> list[Path]:
        return modules_of(HARNESS)

    def test_the_harness_imports_no_toolkit_app(self):
        self.assertTrue(self.harness_modules())
        for path in self.harness_modules():
            relative = path.relative_to(HARNESS).as_posix()
            for module, name in imports_of(path):
                with self.subTest(module=relative, imports=f"{module}.{name}"):
                    self.assertFalse(is_toolkit_import(module, name))

    def test_the_harness_imports_no_frontoffice_app(self):
        """The front office imports the back office, never the reverse: type annotations' imports count too (ADR-056)."""
        for path in self.harness_modules():
            relative = path.relative_to(HARNESS).as_posix()
            for module, _ in imports_of(path):
                with self.subTest(module=relative, imports=module):
                    self.assertFalse(module.startswith("smarter.apps.frontoffice"))

    def test_the_apps_below_never_import_the_harness(self):
        """The harness uses these apps, so an import of it from one of them would be a cycle (ADR-056)."""
        for name in APPS_BELOW:
            modules = modules_of(BACKOFFICE / name)
            self.assertTrue(modules, name)
            for path in modules:
                relative = path.relative_to(BACKOFFICE).as_posix()
                for module, _ in imports_of(path):
                    with self.subTest(module=relative, imports=module):
                        self.assertFalse(module.startswith("smarter.apps.backoffice.harness"))

    def test_the_interview_is_loaded_by_its_path(self):
        """No type checker reads the dotted path of the Interview's loader, so this loads it."""
        self.assertIs(import_string(INTERVIEW_LOADER), load_runner)

    def test_the_rule(self):
        """The rule allows the protocol, and refuses a toolkit's app and class."""
        self.assertFalse(is_toolkit_import("smarter.apps.backoffice.llmtool.toolkit", "Toolkit"))
        self.assertFalse(is_toolkit_import("smarter.apps.backoffice.llmtool.plugin.toolkit", "PluginToolkit"))
        self.assertFalse(is_toolkit_import("smarter.apps.backoffice.visitor.memories", "current_visitor_memories"))
        self.assertTrue(is_toolkit_import("smarter.apps.backoffice.mcpclient.models", "MCPClient"))
        self.assertTrue(is_toolkit_import("smarter.apps.backoffice.llmtool.media.toolkit", "MediaToolkit"))
        self.assertTrue(is_toolkit_import("smarter.apps.backoffice.visitor.memories", "MemoryToolkit"))
        self.assertTrue(is_toolkit_import("smarter.apps.backoffice.llmtool.toolkit", "MediaToolkit"))
