"""
Guard ADR-045's rule 2: the harness's base package imports nothing from the ``openai`` package but ``openai.types``.

OpenAI's Chat Completions types are Smarter's own conversation format, so the base package may build and read them.
Sending a request, and reading a provider's errors, is a provider api's job, e.g.
:mod:`smarter.apps.backoffice.provider.services.text_completion.lib.harness.openai.api`, so that the harness runs
every provider's prompts. The test parses the code, so an import inside a function counts too.
"""

import ast
from pathlib import Path

from smarter.apps.backoffice.provider.services.text_completion.lib.harness import base
from smarter.lib.unittest.base_classes import SmarterTestBase
from smarter.tests.test_core_layering import imported_modules

BASE_PACKAGE = Path(base.__file__).resolve().parent
"""The harness's base package's directory."""

ALLOWED_OPENAI_MODULE = "openai.types"
"""The one module of the ``openai`` package that the base package may import, with its submodules."""


def is_openai_module(module: str) -> bool:
    """
    Return whether a dotted module name is the ``openai`` package or one of its modules.

    :param module: The dotted name, e.g. ``openai.types.chat``.
    :returns: True for ``openai`` and ``openai.<anything>``.
    """
    return module == "openai" or module.startswith("openai.")


def is_allowed(module: str) -> bool:
    """
    Return whether the base package may import a module of the ``openai`` package.

    :param module: The dotted name.
    :returns: True for ``openai.types`` and its submodules.
    """
    return module == ALLOWED_OPENAI_MODULE or module.startswith(ALLOWED_OPENAI_MODULE + ".")


class TestHarnessBaseImports(SmarterTestBase):
    """The base package's modules import only the ``openai`` package's types."""

    def test_the_base_imports_only_openai_types(self):
        offenders = []
        for path in sorted(BASE_PACKAGE.rglob("*.py")):
            tree = ast.parse(path.read_text(), filename=str(path))
            for line, module in imported_modules(tree):
                if is_openai_module(module) and not is_allowed(module):
                    relative_path = path.relative_to(BASE_PACKAGE)
                    offenders.append(f"{relative_path}:{line} imports {module}")
        self.assertEqual(offenders, [], "the harness's base package sends nothing itself: see ADR-045")

    def test_the_guard_sees_an_import_of_openai(self):
        """The guard finds ``import openai`` inside a function, and lets ``openai.types`` through."""
        source = "from openai.types.chat import ChatCompletion\n\ndef send():\n    import openai\n"
        found = imported_modules(ast.parse(source))
        rejected = [module for _, module in found if is_openai_module(module) and not is_allowed(module)]
        self.assertEqual(rejected, ["openai"])
