"""Test the list of toolkit loaders, and that every toolkit class implements the toolkit protocol (ADR-050)."""

import ast
from pathlib import Path
from unittest.mock import MagicMock

from django.utils.module_loading import import_string

from smarter.apps.backoffice.llmtool.actions.toolkit import ActionToolkit
from smarter.apps.backoffice.llmtool.agents.toolkit import AgentToolkit
from smarter.apps.backoffice.llmtool.attachments.toolkit import AttachmentToolkit
from smarter.apps.backoffice.llmtool.extension.toolkit import ExtensionToolkit
from smarter.apps.backoffice.llmtool.media.toolkit import MediaToolkit
from smarter.apps.backoffice.llmtool.plugin.toolkit import PluginToolkit
from smarter.apps.backoffice.llmtool.toolkit import Toolkit
from smarter.apps.backoffice.llmtool.toolkit_loaders import (
    BUILT_IN_TOOLKIT_LOADERS,
    CART,
    PLUGINS,
    RESOURCE_TOOLKIT_LOADERS,
    toolkit_loader,
)
from smarter.apps.backoffice.mcpclient.toolkit import MCPToolkit
from smarter.apps.backoffice.vectorsearch.toolkit import VectorsearchToolkit
from smarter.apps.backoffice.visitor.memories.toolkit import MemoryToolkit
from smarter.apps.frontoffice.appbuilder.assistant.toolkit import AppBuilderToolkit
from smarter.apps.frontoffice.interview.llm.cart import CartToolkit
from smarter.lib.unittest.base_classes import SmarterTestBase

TOOLKIT_CLASSES: tuple[type[Toolkit], ...] = (
    ActionToolkit,
    AgentToolkit,
    AttachmentToolkit,
    AppBuilderToolkit,
    CartToolkit,
    ExtensionToolkit,
    MCPToolkit,
    MediaToolkit,
    MemoryToolkit,
    PluginToolkit,
    VectorsearchToolkit,
)
"""Every toolkit class.

mypy checks that each one is a Toolkit, since the tuple's type says so.
"""

PROTOCOL_METHODS = ("owns", "display_name", "resource_name", "waits_for", "budget_resource", "answer", "cacheable")
"""The methods of the toolkit protocol.

``tools`` is a property of some toolkits, and an attribute of others.
"""

APPS = Path(__file__).resolve().parents[3]
"""The folder of the Django apps, smarter/smarter/apps."""

LOADERS = RESOURCE_TOOLKIT_LOADERS + BUILT_IN_TOOLKIT_LOADERS


def toolkit_classes_in_the_code() -> set[str]:
    """
    Return the names of the classes in the apps whose names end with Toolkit, besides the protocol itself.

    :returns: The class names.
    """
    names = set()
    for path in APPS.rglob("*.py"):
        if "tests" in path.parts:
            continue
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef) and node.name.endswith("Toolkit") and node.name != "Toolkit":
                names.add(node.name)
    return names


class TestToolkitLoaders(SmarterTestBase):
    """Test the loaders that the harness offers the prompt's toolkits with."""

    def test_every_toolkit_class_is_listed(self):
        """A new toolkit class must be added to TOOLKIT_CLASSES, so that mypy checks it against the protocol."""
        listed = set()
        for toolkit_class in TOOLKIT_CLASSES:
            listed.add(toolkit_class.__name__)
        self.assertEqual(toolkit_classes_in_the_code(), listed)

    def test_every_toolkit_class_has_the_protocols_methods(self):
        for toolkit_class in TOOLKIT_CLASSES:
            for name in PROTOCOL_METHODS:
                with self.subTest(toolkit=toolkit_class.__name__, method=name):
                    self.assertTrue(callable(getattr(toolkit_class, name, None)))

    def test_every_loader_loads_nothing_without_a_prompt(self):
        """Each listed loader exists, and a prompt without an LLMClient has no toolkit of its kind."""
        host = MagicMock(prompt=None, model="gpt-test", messages=[])
        host.personalization_paused.return_value = False
        for loader in LOADERS:
            with self.subTest(loader=loader.name):
                self.assertTrue(callable(import_string(loader.path)))
                self.assertIsNone(loader.load(host))

    def test_names_are_unique(self):
        """Each toolkit is kept under its name, so two kinds may not share one."""
        names = [loader.name for loader in LOADERS] + [CART, PLUGINS]
        self.assertEqual(len(names), len(set(names)))

    def test_toolkit_loader_by_name(self):
        for loader in LOADERS:
            self.assertIs(toolkit_loader(loader.name), loader)
        with self.assertRaises(KeyError):
            toolkit_loader(PLUGINS)
