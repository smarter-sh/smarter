"""
``manage.py uninstall_extension``: uninstall a Smarter Extension.

It is uninstalled as the platform admin, and what it created is removed. See
:class:`~smarter.apps.backoffice.llmtool.extension.installer.ExtensionInstaller`.
"""

from smarter.apps.backoffice.llmtool.extension.exceptions import (
    SmarterExtensionException,
)
from smarter.apps.backoffice.llmtool.extension.installer import ExtensionInstaller
from smarter.apps.backoffice.llmtool.models import Extension
from smarter.apps.core.account.caching import smarter_cached_objects
from smarter.lib.django.management.base import SmarterCommand


class Command(SmarterCommand):
    """Uninstall the extension with the given slug."""

    help = "Uninstall a Smarter Extension: its SAM resources, waffle switches, settings, versions and LLMClient links."

    def add_arguments(self, parser):
        """
        Add the ``slug`` argument.

        :param parser: The command's argument parser.
        """
        parser.add_argument("slug", type=str, help="The extension's slug.")

    def handle(self, *args, **options):
        """
        Uninstall the extension, as the platform admin.

        :param args: Unused.
        :param options: The parsed command line options.
        """
        self.handle_begin()
        slug = options["slug"]
        extension = Extension.objects.filter(slug=slug).first()
        if extension is None:
            self.handle_completed_failure(ValueError(slug), f"No extension {slug} is installed.")
            return
        try:
            ExtensionInstaller(user=smarter_cached_objects.smarter_admin).uninstall(extension)
        except SmarterExtensionException as e:
            self.handle_completed_failure(e, f"{slug} was not uninstalled: {e}")
            return
        self.stdout.write(f"Uninstalled {slug}.")
        self.handle_completed_success()
