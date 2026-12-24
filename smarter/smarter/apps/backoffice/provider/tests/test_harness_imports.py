"""
Test that the harness imports no toolkit's app (ADR-050).

The harness asks the prompt's toolkits about their functions through the toolkit protocol, and its loaders live in the
toolkits' own apps, so no module of the harness needs a toolkit's class or its app. The test reads every module's
imports, those inside functions too, without running it.
"""

import ast
from pathlib import Path

from smarter.lib.unittest.base_classes import SmarterTestBase

HARNESS = Path(__file__).resolve().parents[1] / "services" / "text_completion" / "lib" / "harness"
"""The harness's package."""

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

EXEMPT = {
    "base/interview/interviews.py": "holds an order's cart toolkit while its cart step waits (ADR-050, Negative)",
}
"""Modules that may import a toolkit's app, and why."""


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


class TestHarnessImports(SmarterTestBase):
    """Test that the harness reaches the toolkits only through the toolkit protocol."""

    def harness_modules(self) -> list[Path]:
        modules = []
        for path in sorted(HARNESS.rglob("*.py")):
            if "tests" in path.parts:
                continue
            modules.append(path)
        return modules

    def test_the_harness_imports_no_toolkit_app(self):
        self.assertTrue(self.harness_modules())
        for path in self.harness_modules():
            relative = path.relative_to(HARNESS).as_posix()
            if relative in EXEMPT:
                continue
            for module, name in imports_of(path):
                with self.subTest(module=relative, imports=f"{module}.{name}"):
                    self.assertFalse(is_toolkit_import(module, name))

    def test_every_exemption_is_needed(self):
        """An exemption whose module no longer imports a toolkit's app is removed."""
        for relative in EXEMPT:
            path = HARNESS / relative
            with self.subTest(module=relative):
                self.assertTrue(path.exists())
                toolkit_imports = []
                for module, name in imports_of(path):
                    if is_toolkit_import(module, name):
                        toolkit_imports.append(module)
                self.assertTrue(toolkit_imports)

    def test_the_rule(self):
        """The rule allows the protocol, and refuses a toolkit's app and class."""
        self.assertFalse(is_toolkit_import("smarter.apps.backoffice.llmtool.toolkit", "Toolkit"))
        self.assertFalse(is_toolkit_import("smarter.apps.backoffice.llmtool.plugin.toolkit", "PluginToolkit"))
        self.assertFalse(is_toolkit_import("smarter.apps.backoffice.visitor.memories", "current_visitor_memories"))
        self.assertTrue(is_toolkit_import("smarter.apps.backoffice.mcpclient.models", "MCPClient"))
        self.assertTrue(is_toolkit_import("smarter.apps.backoffice.llmtool.media.toolkit", "MediaToolkit"))
        self.assertTrue(is_toolkit_import("smarter.apps.backoffice.visitor.memories", "MemoryToolkit"))
        self.assertTrue(is_toolkit_import("smarter.apps.backoffice.llmtool.toolkit", "MediaToolkit"))
