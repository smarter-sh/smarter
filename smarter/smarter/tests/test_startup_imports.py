"""
A Smarter process doesn't import the heavy packages that only a few code paths need (issue #1118).

Every Smarter process, the app's and every Celery worker's, imports every installed app, every task module and,
for the app, the url configuration. A package that one of those modules imports at its top is in the memory of every
process of every pod, whether or not that process ever uses it. These packages are imported by the functions that use
them instead.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

from smarter.lib.unittest.base_classes import SmarterTestBase

PROJECT_DIRECTORY = Path(__file__).resolve().parent.parent.parent
"""The directory that holds the ``smarter`` package, from which a new process can import it."""

LAZY_PACKAGES = {
    "fpdf": "only the Proxies' month-end report renders a PDF (smarter.apps.backoffice.proxy.reports.month_end_pdf).",
    "google.genai": "only the version api reported its version, which it now reads from the package's metadata.",
    "numpy": "qdrant_client imports it, and Smarter's own use of it is inside a function.",
    "pandas": "only the version api reported its version, which it now reads from the package's metadata.",
    "paramiko": "only an SqlConnection's SSH tunnel uses it (smarter.apps.backoffice.connection.ssh).",
    "qdrant_client": "only a Qdrant vectorstore's operations use it (smarter.apps.backoffice.vectorstore.execution).",
}
"""The packages that a new process must not import, by name, and why each is left to the code that uses it."""

STARTUP = """
import json
import sys

import django

django.setup()

from django.conf import settings
from importlib import import_module

from smarter.workers.celery import app

app.loader.import_default_modules()
import_module(settings.ROOT_URLCONF)
names = json.loads(sys.argv[1])
loaded = [name for name in names if name in sys.modules]
print(json.dumps(loaded))
"""
"""What a new process runs: Django's setup, every task module, as a Celery worker imports them, and the urls."""


def packages_imported_at_startup(names: list[str]) -> list[str]:
    """
    Start a new Python process as Smarter's processes start, and return which of the packages it imported.

    A new process is needed: this one has imported whatever the tests that ran before needed.

    :param names: The packages' names.
    :returns: The names of those that the new process imported.
    """
    environment = dict(os.environ)
    completed = subprocess.run(  # nosec B603 - the interpreter running these tests, with a fixed script.
        [sys.executable, "-c", STARTUP, json.dumps(names)],
        cwd=PROJECT_DIRECTORY,
        env=environment,
        capture_output=True,
        text=True,
        timeout=300,
        check=True,
    )
    last_line = completed.stdout.strip().splitlines()[-1]
    loaded = json.loads(last_line)
    return loaded


class TestStartupImports(SmarterTestBase):
    """A new Smarter process leaves the heavy packages that few code paths use to the code that uses them."""

    def test_heavy_packages_are_not_imported_at_startup(self):
        """Django's setup, every task module and the urls import none of LAZY_PACKAGES."""
        names = sorted(LAZY_PACKAGES)
        loaded = packages_imported_at_startup(names)
        self.assertEqual(loaded, [], "Import the package inside the function that uses it (issue #1118).")

    def test_a_package_that_is_imported_is_reported(self):
        """The check would see a package that the startup imports, e.g. Django itself."""
        loaded = packages_imported_at_startup(["django", "not_a_package_at_all"])
        self.assertEqual(loaded, ["django"])
