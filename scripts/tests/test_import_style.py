"""
Tests of scripts/import_style.py, the hook that fixes imports of a file's own package and modules imported twice.

They need only the standard library. Each test writes a small package into a temporary folder. Run them from
the repository's root:

    python -m unittest discover -s scripts/tests -t scripts
"""

import importlib.util
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

SCRIPT_PATH = Path(__file__).resolve().parent.parent / "import_style.py"
spec = importlib.util.spec_from_file_location("import_style", SCRIPT_PATH)
import_style = importlib.util.module_from_spec(spec)
spec.loader.exec_module(import_style)


class ImportStyleTestCase(unittest.TestCase):
    """A temporary repository whose package root, ``smarter``, holds the package ``smarter``."""

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.root = Path(self.folder.name) / "smarter"
        patcher = mock.patch.object(import_style, "PACKAGE_ROOT", self.root)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.folder.cleanup)

    def write(self, relative: str, text: str = "") -> Path:
        """Write a module, and an ``__init__.py`` in each of its folders, and return its path."""
        path = self.root / relative
        folder = path.parent
        while folder != self.root.parent:
            folder.mkdir(parents=True, exist_ok=True)
            init = folder / "__init__.py"
            if not init.exists():
                init.write_text("")
            folder = folder.parent
        path.write_text(textwrap.dedent(text))
        return path

    def fix(self, path: Path) -> tuple[bool, list[str]]:
        """Fix a file, and return what fix_file returns."""
        return import_style.fix_file(path, write=True)


class TestOwnPackage(ImportStyleTestCase):
    """Imports of the file's own package, by full path, become single-dot imports."""

    def test_a_sibling_module(self):
        """A module in the same folder is imported with a single dot."""
        self.write("smarter/drives/base.py", "class CloudDrive: ...\n")
        path = self.write("smarter/drives/dropbox.py", "from smarter.drives.base import CloudDrive\n")
        changed, problems = self.fix(path)
        self.assertTrue(changed)
        self.assertEqual(problems, [])
        self.assertEqual(path.read_text(), "from .base import CloudDrive\n")

    def test_a_module_below(self):
        """A module of a folder below the file's own is imported with a single dot too."""
        self.write("smarter/plugin/drives/base.py", "class CloudDrive: ...\n")
        path = self.write("smarter/plugin/library.py", "from smarter.plugin.drives.base import CloudDrive\n")
        self.fix(path)
        self.assertEqual(path.read_text(), "from .drives.base import CloudDrive\n")

    def test_the_package_itself(self):
        """A name of the file's own package comes from ``.``."""
        self.write("smarter/drives/base.py")
        path = self.write("smarter/drives/dropbox.py", "from smarter.drives import base\n")
        self.fix(path)
        self.assertEqual(path.read_text(), "from . import base\n")

    def test_another_package_keeps_its_path(self):
        """An import from outside the file's package keeps its full path: no ``..``."""
        self.write("smarter/lib/json.py")
        text = "from smarter.lib import json\n"
        path = self.write("smarter/apps/views.py", text)
        changed, _ = self.fix(path)
        self.assertFalse(changed)
        self.assertEqual(path.read_text(), text)

    def test_a_script_is_left_alone(self):
        """A file that runs as a script keeps full paths, since a relative import fails in a script."""
        self.write("smarter/tools/base.py")
        text = 'from smarter.tools.base import x\n\nif __name__ == "__main__":\n    x()\n'
        path = self.write("smarter/tools/run.py", text)
        changed, _ = self.fix(path)
        self.assertFalse(changed)

    def test_migrations_are_left_alone(self):
        """Released migrations are never edited."""
        self.write("smarter/app/models.py")
        text = "from smarter.app.models import X\n"
        path = self.write("smarter/app/migrations/0002_x.py", text)
        changed, _ = self.fix(path)
        self.assertFalse(changed)

    def test_report_only(self):
        """Without ``--fix``, the file is reported and not changed."""
        self.write("smarter/drives/base.py")
        text = "from smarter.drives.base import x\n"
        path = self.write("smarter/drives/dropbox.py", text)
        changed, _ = import_style.fix_file(path, write=False)
        self.assertTrue(changed)
        self.assertEqual(path.read_text(), text)


class TestDoubleImports(ImportStyleTestCase):
    """A module imported both as a module and for its names is imported once."""

    def test_the_module_is_kept(self):
        """``Switches`` becomes ``waffle.Switches``, and the import of names goes."""
        self.write("smarter/lib/waffle.py")
        path = self.write(
            "smarter/apps/views.py",
            """\
            from smarter.lib import waffle
            from smarter.lib.waffle import Switches

            ON = waffle.switch_is_active(Switches.LOGGING)
            """,
        )
        changed, problems = self.fix(path)
        self.assertTrue(changed)
        self.assertEqual(problems, [])
        expected = "from smarter.lib import waffle\n\nON = waffle.switch_is_active(waffle.Switches.LOGGING)\n"
        self.assertEqual(path.read_text(), expected)

    def test_a_wide_character_before_a_name(self):
        """A name after a character of several bytes, e.g. "ｉ", is rewritten at its own position."""
        self.write("smarter/lib/waffle.py")
        path = self.write(
            "smarter/apps/views.py",
            """\
            from smarter.lib import waffle
            from smarter.lib.waffle import Switches

            ON = ("ｉ", waffle.ASCII, Switches)
            """,
        )
        self.fix(path)
        self.assertIn('ON = ("ｉ", waffle.ASCII, waffle.Switches)\n', path.read_text())

    def test_an_import_inside_a_function_is_not_a_double_import(self):
        """A module imported inside a function binds its name there alone, so the top-level names stay."""
        self.write("smarter/lib/waffle.py")
        source = """\
            from smarter.lib.waffle import Switches

            ON = Switches.X


            def reload():
                from smarter.lib import waffle

                return waffle
            """
        path = self.write("smarter/apps/views.py", source)
        changed, problems = self.fix(path)
        self.assertFalse(changed)
        self.assertEqual(problems, [])
        self.assertEqual(path.read_text(), textwrap.dedent(source))

    def test_the_other_names_of_the_module_import_stay(self):
        """The statement that imports the module, and its other names, stays as it is."""
        self.write("smarter/lib/waffle.py")
        self.write("smarter/lib/json.py")
        path = self.write(
            "smarter/apps/views.py",
            """\
            from smarter.lib import json, waffle
            from smarter.lib.waffle import Switches

            ON = waffle.on(Switches.X, json.dumps)
            """,
        )
        self.fix(path)
        text = path.read_text()
        self.assertIn("from smarter.lib import json, waffle\n", text)
        self.assertNotIn("from smarter.lib.waffle import", text)
        self.assertIn("ON = waffle.on(waffle.Switches.X, json.dumps)", text)

    def test_logging_keeps_the_module(self):
        """Smarter's logging is used through its module too, as ``logging.getSmarterLogger`` is."""
        self.write("smarter/lib/logging.py")
        path = self.write(
            "smarter/apps/views.py",
            """\
            from smarter.lib import logging
            from smarter.lib.logging import WaffleSwitchedLoggerWrapper

            logger = WaffleSwitchedLoggerWrapper(logging.getSmarterLogger(__name__))
            """,
        )
        self.fix(path)
        expected = "from smarter.lib import logging\n\nlogger = logging.WaffleSwitchedLoggerWrapper(logging.getSmarterLogger(__name__))\n"
        self.assertEqual(path.read_text(), expected)

    def test_a_module_used_as_an_object_is_kept(self):
        """A module that a test patches stays, and its names are used through it."""
        self.write("smarter/app/tasks.py")
        path = self.write(
            "smarter/apps/tests/test_x.py",
            """\
            from smarter.app import tasks
            from smarter.app.tasks import run

            patcher = patch.object(tasks, "send")
            run()
            """,
        )
        self.fix(path)
        text = path.read_text()
        self.assertNotIn("from smarter.app.tasks import", text)
        self.assertIn("tasks.run()", text)

    def test_a_local_name_is_left_alone(self):
        """A function of the file with the name of a module attribute stays, and the module's own is used through it."""
        self.write("smarter/lib/waffle.py")
        path = self.write(
            "smarter/apps/views.py",
            """\
            from smarter.lib import waffle
            from smarter.lib.waffle import Switches

            def on():
                return True

            X = waffle.on(Switches.X)
            """,
        )
        self.fix(path)
        text = path.read_text()
        self.assertIn("X = waffle.on(waffle.Switches.X)", text)
        self.assertNotIn("from smarter.lib.waffle import", text)

    def test_a_submodule_is_not_a_double_import(self):
        """Importing a package and one of its submodules imports two modules, not one twice."""
        self.write("smarter/app/tasks/queue.py")
        text = "from smarter.app import tasks\nfrom smarter.app.tasks import queue\n\nX = (tasks, queue)\n"
        path = self.write("smarter/apps/tests/test_x.py", text)
        changed, _ = self.fix(path)
        self.assertFalse(changed)

    def test_a_comment_inside_an_import_is_reported(self):
        """An import with a comment inside it is reported, and left as it is."""
        self.write("smarter/lib/waffle.py")
        text = "from smarter.lib import waffle\nfrom smarter.lib.waffle import (  # the switches\n    Switches,\n)\n"
        path = self.write("smarter/apps/views.py", text)
        _, problems = self.fix(path)
        self.assertEqual(len(problems), 1)
        self.assertIn("comment", problems[0])
        self.assertEqual(path.read_text(), text)

    def test_a_trailing_comment_survives(self):
        """A comment after an import statement, on its line, is kept."""
        self.write("smarter/drives/base.py")
        path = self.write("smarter/drives/dropbox.py", "from smarter.drives.base import x  # noqa: F401\n")
        self.fix(path)
        self.assertEqual(path.read_text(), "from .base import x  # noqa: F401\n")


class TestMain(ImportStyleTestCase):
    """The command line."""

    def test_exit_codes(self):
        """It exits with 1 when a file needs fixing, and 0 when nothing does."""
        self.write("smarter/drives/base.py")
        path = self.write("smarter/drives/dropbox.py", "from smarter.drives.base import x\n")
        with mock.patch("builtins.print"):
            self.assertEqual(import_style.main([str(path)]), 1)
            self.assertEqual(import_style.main(["--fix", str(path)]), 1)
            self.assertEqual(import_style.main([str(path)]), 0)


if __name__ == "__main__":
    unittest.main()
