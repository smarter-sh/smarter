"""
``manage.py install_official_extensions``: install the official Smarter Extensions from the registry.

``initialize_platform`` runs it before it loads the example manifests, because an LLMClient that lists an extension that
isn't installed is skipped.
"""

from smarter.apps.backoffice.llmtool.const import OFFICIAL_EXTENSIONS
from smarter.apps.backoffice.llmtool.extension import registry
from smarter.apps.backoffice.llmtool.extension.exceptions import (
    SmarterExtensionInstallError,
)
from smarter.apps.backoffice.llmtool.extension.installer import (
    ExtensionInstaller,
    SettingInput,
)
from smarter.apps.backoffice.llmtool.extension.manifest import ExtensionSettingType
from smarter.apps.backoffice.llmtool.extension.settings import missing_required_settings
from smarter.apps.backoffice.llmtool.models import Extension
from smarter.apps.core.account.caching import smarter_cached_objects
from smarter.apps.core.secret.models import Secret
from smarter.lib.django.management.base import SmarterCommand


class Command(SmarterCommand):
    """Install, or update, and enable the official extensions."""

    help = (
        "Install, or update, the official Smarter Extensions from the registry, and enable those whose required "
        "settings can be configured. One whose required api key isn't set is installed, disabled, with a warning. "
        "Does nothing while the registry is disabled. Exits with code 1 if an official "
        "extension could not be installed and enabled, e.g. because it is not compatible with this platform."
    )

    def configure(self, installer: ExtensionInstaller, extension: Extension) -> None:
        """
        Configure each unset secret setting whose name is the name of one of the platform admin's Secrets.

        ``initialize_providers`` creates the platform's Secrets, e.g. ``google_maps_api_key``, which
        the weather extension's setting of the same name then uses.

        :param installer: The installer.
        :param extension: The extension.
        """
        manifest = extension.installed_version.parsed_manifest  # type: ignore[union-attr]
        owner = smarter_cached_objects.smarter_admin_user_profile
        values: dict[str, SettingInput] = {}
        for spec in manifest.smarter.settings:
            secret = Secret.objects.filter(user_profile=owner, name=spec.name).first()
            if spec.type == ExtensionSettingType.SECRET and secret is not None and not extension.settings.filter(name=spec.name).exists():  # type: ignore[attr-defined]
                values[spec.name] = secret
        if values:
            installer.configure(extension, values)

    def install(self) -> None:
        """
        Install, or update, and enable each official extension, as the Smarter admin.

        One whose required api key the platform doesn't have, e.g. the weather extension's Google Maps key, is left
        disabled, with a warning: every vendor's key is optional, and none may fail a deployment.

        :raises SmarterExtensionInstallError: If any official extension was not installed and enabled for another
            reason, after every one was attempted: the example LLMClients that use a missing official extension are
            skipped, so a deployment without one is broken, and the init job must fail.
        """
        if not registry.is_enabled():
            self.stdout.write(self.style.WARNING("The extension registry is disabled: no extensions were installed."))
            return
        installer = ExtensionInstaller(user=smarter_cached_objects.smarter_admin)
        failed = []
        for slug in OFFICIAL_EXTENSIONS:
            try:
                existing = Extension.objects.filter(slug=slug).first()
                if existing is not None and existing.source != "registry":
                    self.stdout.write(self.style.WARNING(f"Skipped {slug}: it was installed from an uploaded archive."))
                    continue
                extension = registry.install_from_registry(slug, user=smarter_cached_objects.smarter_admin)
                self.configure(installer, extension)
                manifest = extension.installed_version.parsed_manifest  # type: ignore[union-attr]
                missing = missing_required_settings(extension, manifest)
                if missing:
                    names = ", ".join(missing)
                    self.stdout.write(
                        self.style.WARNING(f"{slug} can't be used until these settings are configured: {names}")
                    )
                    continue
                if not extension.enabled:
                    installer.enable(extension)
                self.stdout.write(f"Installed and enabled {slug} {extension.installed_version.version}.")  # type: ignore[union-attr]
            # pylint: disable=broad-except
            except Exception as e:
                failed.append(f"{slug}: {e}")
        if failed:
            message = "Official extensions that were not installed and enabled:\n" + "\n".join(failed)
            self.stdout.write(self.style.ERROR(message))
            raise SmarterExtensionInstallError(message)

    def handle(self, *args, **options):
        """Install, or update, and enable the official extensions."""
        self.handle_begin()
        try:
            self.install()
        # pylint: disable=broad-except
        except Exception as exc:
            # exits with code 1.
            self.handle_completed_failure(exc, f"Failed to install the official extensions: {exc}")
            raise
        self.handle_completed_success()
