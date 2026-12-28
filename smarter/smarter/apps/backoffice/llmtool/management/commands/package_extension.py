"""
``manage.py package_extension``: build a Smarter Extension's archive from its source directory.

The archive is what :mod:`~smarter.apps.backoffice.llmtool.management.commands.install_extension` and the extension
registry accept. ``--output`` names the directory that it is written to.
"""

from pathlib import Path

from smarter.apps.backoffice.llmtool.extension.archive import (
    ExtensionArchive,
    build_archive,
)
from smarter.apps.backoffice.llmtool.extension.exceptions import (
    SmarterExtensionException,
)
from smarter.lib.django.management.base import SmarterCommand


class Command(SmarterCommand):
    """Build an extension's archive, and print its path and sha256."""

    help = (
        "Build a Smarter Extension's .zip archive, <slug>-<version>.zip, from its source directory, and print "
        "its sha256 for the registry. The same source always builds the same archive."
    )

    def add_arguments(self, parser):
        """
        Add the ``path`` and ``--output`` arguments.

        :param parser: The command's argument parser.
        """
        parser.add_argument("path", type=str, help="The extension's source directory, which holds its pyproject.toml.")
        parser.add_argument("--output", type=str, default=".", help="The directory to write the archive to.")

    def handle(self, *args, **options):
        """
        Build the archive from the source directory, write it to the output directory, and print its path and sha256.

        :param args: Unused.
        :param options: The parsed command line options.
        """
        self.handle_begin()
        source, output = Path(options["path"]), Path(options["output"])
        try:
            archive = ExtensionArchive(build_archive(source))
            output.mkdir(parents=True, exist_ok=True)
            target = output / f"{archive.manifest.slug}-{archive.manifest.version}.zip"
            target.write_bytes(archive.data)
        except (OSError, SmarterExtensionException) as e:
            self.handle_completed_failure(e, f"{source} could not be packaged: {e}")
            return
        self.stdout.write(f"{target}\nsha256: {archive.sha256}")
        self.handle_completed_success()
