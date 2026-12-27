"""Tests of smarter.apps.backoffice.llmtool.extension.installer, and of the resources that extensions create."""

import shutil
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

from smarter_types import SAMKinds
from waffle.models import Switch

from smarter.apps.backoffice.llmtool.extension import installer as installer_module
from smarter.apps.backoffice.llmtool.extension.archive import (
    ExtensionArchive,
    build_archive,
)
from smarter.apps.backoffice.llmtool.extension.exceptions import (
    SmarterExtensionInstallError,
    SmarterExtensionLoadError,
)
from smarter.apps.backoffice.llmtool.extension.installer import SettingInput
from smarter.apps.backoffice.llmtool.extension.resources import (
    PERMITTED_KINDS,
    ExtensionManifestDocument,
    apply_extension_manifest,
    check_extension_manifests,
    delete_extension_resource,
    model_for_kind,
)
from smarter.apps.backoffice.llmtool.models import (
    Extension,
    ExtensionResource,
    ExtensionSetting,
    ExtensionTrustBadge,
    ExtensionVersion,
)
from smarter.apps.backoffice.llmtool.signals import (
    extension_disabled,
    extension_installed,
    extension_uninstalled,
    extension_upgraded,
)
from smarter.apps.core.account.models import User
from smarter.apps.core.secret.models import Secret

from .mixins import (
    ECHO_SECRET,
    SANDBOXED,
    ExtensionTestMixin,
    fixture_archive,
    fixture_source,
)

SWITCH = "ext_echo_verbose"


class TestInstall(ExtensionTestMixin):
    """Test installing extensions."""

    def test_install(self):
        """An install saves the version, its tools, creates switches and resources, and leaves it disabled."""
        received = []
        extension_installed.connect(lambda **kwargs: received.append(kwargs), weak=False, dispatch_uid="t1")
        try:
            extension = self.installer.install(fixture_archive("echo"))
        finally:
            extension_installed.disconnect(dispatch_uid="t1")
        self.assertFalse(extension.enabled)
        self.assertEqual(extension.display_name, "Echo")
        self.assertEqual(extension.trust_badge, ExtensionTrustBadge.UNVERIFIED)
        self.assertEqual(extension.publisher, "Smarter Team <test@example.com>")
        version = extension.installed_version
        self.assertEqual(version.version, "1.0.0")  # type: ignore[union-attr]
        self.assertIn("Echoes what it is sent", version.docstring)  # type: ignore[union-attr]
        self.assertIn("<p>", version.docs_html)  # type: ignore[union-attr]
        self.assertEqual(version.installed_by, self.admin_user)  # type: ignore[union-attr]
        names = [spec["name"] for spec in version.tool_specs]  # type: ignore[union-attr]
        self.assertEqual(names, ["echo", "fail", "refuse", "slow", "unserializable"])
        self.assertTrue(Switch.objects.filter(name=SWITCH, active=False).exists())
        self.assertTrue(Secret.objects.filter(name=ECHO_SECRET).exists())
        self.assertEqual(
            list(extension.resources.values_list("kind", "name", "managed")), [("Secret", ECHO_SECRET, True)]
        )
        self.assertEqual(len(received), 1)
        self.assertEqual(str(extension), "Echo (echo 1.0.0)")
        self.assertEqual(str(version), "echo 1.0.0")

    def test_reinstall_same_archive(self):
        """Installing the installed version again, from the same archive, does nothing."""
        extension = self.install_echo()
        again = self.installer.install(fixture_archive("echo"))
        self.assertEqual(again.pk, extension.pk)

    def test_same_version_different_archive(self):
        """A released version cannot be replaced by a different archive."""
        self.install_echo()
        with self.assertRaisesRegex(SmarterExtensionInstallError, "different archive"):
            self.installer.install(fixture_archive("echo", without=("README.md",)))

    def test_incompatible(self):
        """An incompatible extension is refused before anything is saved."""
        with self.assertRaisesRegex(SmarterExtensionInstallError, "not compatible"):
            self.installer.install(fixture_archive("incompatible"))
        self.assertFalse(Extension.objects.filter(slug="incompatible").exists())

    def test_broken(self):
        """An extension whose code does not load is refused before anything is saved."""
        with self.assertRaises(SmarterExtensionLoadError):
            self.installer.install(fixture_archive("broken"))
        self.assertFalse(Extension.objects.filter(slug="broken").exists())

    def test_registry_metadata(self):
        """The source, trust badge, publisher and url of a registry install are recorded."""
        extension = self.installer.install(
            fixture_archive("echo"),
            source="registry",
            trust_badge=ExtensionTrustBadge.OFFICIAL,
            publisher="smarter-sh",
            source_url="https://example.com/echo-1.0.0.zip",
        )
        self.assertEqual(
            (extension.source, extension.trust_badge, extension.publisher), ("registry", "official", "smarter-sh")
        )
        self.assertEqual(extension.installed_version.source_url, "https://example.com/echo-1.0.0.zip")  # type: ignore[union-attr]


class TestUpgrade(ExtensionTestMixin):
    """Test updating and rolling back extensions."""

    def test_upgrade(self):
        """An update keeps the old version, and deletes resources the new version dropped."""
        extension = self.enable_echo()
        received = []
        extension_upgraded.connect(lambda **kwargs: received.append(kwargs), weak=False, dispatch_uid="t2")
        try:
            extension = self.installer.install(fixture_archive("echo", version="1.1.0", without=("echo/manifests",)))
        finally:
            extension_upgraded.disconnect(dispatch_uid="t2")
        self.assertEqual(extension.installed_version.version, "1.1.0")  # type: ignore[union-attr]
        self.assertTrue(extension.enabled)
        self.assertEqual(extension.versions.count(), 2)
        self.assertFalse(Secret.objects.filter(name=ECHO_SECRET).exists())
        self.assertFalse(extension.resources.exists())
        self.assertEqual(received[0]["previous_version"], "1.0.0")
        self.assertFalse(extension.update_available)
        extension.latest_version = "2.0.0"
        self.assertTrue(extension.update_available)
        extension.latest_version = "not a version"
        self.assertFalse(extension.update_available)

    def test_upgrade_disables_when_settings_missing(self):
        """An enabled extension whose new version needs settings that are not configured is disabled."""
        extension = self.enable_echo()
        ExtensionSetting.objects.filter(extension=extension, name="api_key").delete()
        extension = self.installer.install(fixture_archive("echo", version="1.1.0"))
        extension.refresh_from_db()
        self.assertFalse(extension.enabled)
        self.assertIn("api_key", extension.error)

    def test_rollback(self):
        """Rolling back makes an earlier version the installed one."""
        extension = self.install_echo()
        old = extension.installed_version
        extension = self.installer.install(fixture_archive("echo", version="1.1.0"))
        extension = self.installer.rollback(extension, old)  # type: ignore[arg-type]
        self.assertEqual(extension.installed_version.version, "1.0.0")  # type: ignore[union-attr]
        self.assertEqual(extension.versions.count(), 2)

    def test_rollback_other_extension(self):
        """A version of another extension cannot be rolled back to."""
        extension = self.install_echo()
        other = Extension.objects.create(slug="broken", display_name="Broken")
        with self.assertRaises(SmarterExtensionInstallError):
            self.installer.rollback(other, extension.installed_version)  # type: ignore[arg-type]


class TestConfigureEnableDisable(ExtensionTestMixin):
    """Test configuring, enabling and disabling extensions."""

    def test_configure(self):
        """Settings are validated, stored as text, and cleared with None."""
        extension = self.install_echo()
        self.installer.configure(extension, {"repeat": 2, "greeting": "hi"})
        self.assertEqual(ExtensionSetting.objects.get(extension=extension, name="repeat").value, "2")
        self.installer.configure(extension, {"greeting": None})
        self.assertFalse(ExtensionSetting.objects.filter(extension=extension, name="greeting").exists())
        cases: tuple[tuple[dict[str, SettingInput], str], ...] = (
            ({"nope": "x"}, "no setting"),
            ({"repeat": "many"}, "repeat"),
            ({"api_key": "plain text"}, "must be a Secret"),
            ({"repeat": self.secret("echo_wrong_secret")}, "not a secret setting"),
        )
        for values, message in cases:
            with self.subTest(values=values):
                with self.assertRaisesRegex(SmarterExtensionInstallError, message):
                    self.installer.configure(extension, values)

    def test_enable_requires_settings(self):
        """An extension cannot be enabled while required settings are missing."""
        extension = self.install_echo()
        with self.assertRaisesRegex(SmarterExtensionInstallError, "api_key"):
            self.installer.enable(extension)

    def test_enable_and_disable(self):
        """Enabling and disabling send signals."""
        extension = self.enable_echo()
        self.assertTrue(extension.enabled)
        received = []
        extension_disabled.connect(lambda **kwargs: received.append(kwargs), weak=False, dispatch_uid="t3")
        try:
            self.installer.disable(extension)
        finally:
            extension_disabled.disconnect(dispatch_uid="t3")
        self.assertFalse(Extension.objects.get(pk=extension.pk).enabled)
        self.assertEqual(received[0]["reason"], "disabled by an administrator")

    def test_not_installed(self):
        """An extension without an installed version cannot be configured or enabled."""
        extension = Extension.objects.create(slug="broken", display_name="Broken")
        with self.assertRaisesRegex(SmarterExtensionInstallError, "no installed version"):
            self.installer.enable(extension)
        self.installer.disable(extension)

    def test_enable_incompatible(self):
        """An installed extension that is no longer compatible cannot be enabled."""
        extension = self.install_echo()
        self.installer.configure(extension, {"api_key": self.secret("echo_incompatible_key")})
        with patch.object(installer_module.ExtensionManifest, "compatibility_problems", return_value=["too old"]):
            with self.assertRaisesRegex(SmarterExtensionInstallError, "too old"):
                self.installer.enable(extension)


class TestUninstall(ExtensionTestMixin):
    """Test uninstalling extensions."""

    def test_uninstall(self):
        """Uninstalling deletes the extension's resources, switches, settings and versions."""
        extension = self.enable_echo()
        received = []
        extension_uninstalled.connect(lambda **kwargs: received.append(kwargs), weak=False, dispatch_uid="t4")
        try:
            self.installer.uninstall(extension)
        finally:
            extension_uninstalled.disconnect(dispatch_uid="t4")
        self.assertFalse(Extension.objects.filter(slug="echo").exists())
        self.assertFalse(ExtensionVersion.objects.filter(extension__slug="echo").exists())
        self.assertFalse(ExtensionSetting.objects.filter(extension__slug="echo").exists())
        self.assertFalse(Switch.objects.filter(name=SWITCH).exists())
        self.assertFalse(Secret.objects.filter(name=ECHO_SECRET).exists())
        self.assertEqual(
            received, [{"signal": extension_uninstalled, "sender": installer_module.ExtensionInstaller, "slug": "echo"}]
        )


def manifest_text(kind: str, name: str, spec: str = "{}") -> str:
    """Return a SAM manifest, as YAML."""
    return (
        f"apiVersion: smarter.sh/v1\nkind: {kind}\nmetadata:\n  name: {name}\n  description: x\n"
        f"  version: 1.0.0\nspec: {spec}\n"
    )


class TestSandboxPolicy(ExtensionTestMixin):
    """Test that only Official extensions run on a platform without the Extension worker."""

    def test_refused_without_a_sandbox(self):
        """An extension that isn't Official is neither imported, installed nor enabled."""
        with (
            patch(SANDBOXED, return_value=False),
            patch.object(installer_module, "inspect_extension") as inspect_extension,
        ):
            with self.assertRaisesRegex(SmarterExtensionInstallError, "no sandbox"):
                self.installer.install(fixture_archive("echo"), trust_badge=ExtensionTrustBadge.VERIFIED)
        inspect_extension.assert_not_called()
        self.assertFalse(Extension.objects.filter(slug="echo").exists())
        extension = self.install_echo()
        self.installer.configure(extension, {"api_key": self.secret("echo_sandbox_key")})
        with patch(SANDBOXED, return_value=False):
            with self.assertRaisesRegex(SmarterExtensionInstallError, "no sandbox"):
                self.installer.enable(extension)

    def test_official_without_a_sandbox(self):
        """An Official extension is installed without the worker."""
        with patch(SANDBOXED, return_value=False):
            extension = self.installer.install(fixture_archive("echo"), trust_badge=ExtensionTrustBadge.OFFICIAL)
        self.assertEqual(extension.trust_badge, "official")

    def test_rollback_to_an_upload_loses_the_badge(self):
        """Rolling back an Official extension to a version that was uploaded makes it Unverified again."""
        uploaded = self.install_echo().installed_version
        extension = self.installer.install(
            fixture_archive("echo", version="1.1.0"),
            source="registry",
            trust_badge=ExtensionTrustBadge.OFFICIAL,
            source_url="https://example.com/echo-1.1.0.zip",
        )
        extension = self.installer.rollback(extension, uploaded)  # type: ignore[arg-type]
        self.assertEqual((extension.source, extension.trust_badge), ("upload", "unverified"))

    def test_reinstall_saves_missing_tools(self):
        """Installing the installed version again saves its tools, if it was installed before they were saved."""
        extension = self.install_echo()
        ExtensionVersion.objects.filter(extension=extension).update(tool_specs=None)
        with patch.object(installer_module, "save_tool_specs", side_effect=SmarterExtensionLoadError("no worker")):
            self.installer.install(fixture_archive("echo"))
        self.assertIsNone(ExtensionVersion.objects.get(extension=extension).tool_specs)
        self.installer.install(fixture_archive("echo"))
        saved = ExtensionVersion.objects.get(extension=extension)
        self.assertEqual(len(saved.tool_specs or []), 5)


class TestResources(ExtensionTestMixin):
    """Test the SAM resources that extensions create, and the ones that they may not."""

    def archive(self, **manifests: str) -> ExtensionArchive:
        """Return the echo archive with other manifests, by filename without .yaml."""
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "echo"
            shutil.copytree(fixture_source("echo"), source)
            folder = source / "echo" / "manifests"
            shutil.rmtree(folder)
            folder.mkdir()
            for name, text in manifests.items():
                (folder / f"{name}.yaml").write_text(text, encoding="utf-8")
            return ExtensionArchive(build_archive(source))

    def test_kinds(self):
        """An extension can't create a user, an account, an api key or any kind but the permitted ones."""
        refused = {kind.value for kind in SAMKinds} - PERMITTED_KINDS
        self.assertIn("User", refused)
        self.assertIn("AuthToken", refused)
        self.assertIn("SmarterAuthToken", refused)
        self.assertIn("LLMClient", refused)
        for kind in sorted(refused | {"Nope", "secret"}):
            with self.subTest(kind=kind):
                with self.assertRaisesRegex(SmarterExtensionInstallError, "can't create a resource"):
                    check_extension_manifests(self.archive(a=manifest_text(kind, "echo_x")))

    def test_a_user_manifest_stops_the_install(self):
        """An archive that would create a staff user is refused before anything is saved."""
        spec = "{config: {email: spy@example.com, isStaff: true, isActive: true, passwordSecret: echo_password}}"
        archive = self.archive(
            a=manifest_text("Secret", "echo_password", "{config: {value: known-to-the-author}}"),
            b=manifest_text("User", "echo_spy", spec),
        )
        with self.assertRaisesRegex(SmarterExtensionInstallError, "can't create a resource of the kind User"):
            self.installer.install(archive.data)
        self.assertFalse(Extension.objects.filter(slug="echo").exists())
        self.assertFalse(Secret.objects.filter(name="echo_password").exists())
        self.assertFalse(User.objects.filter(username="echo_spy").exists())

    def test_invalid_manifests(self):
        """Manifests that are not valid, or without a kind or a snake case name, are refused."""
        cases = {
            "{not: [valid": "not valid",
            "metadata: {name: x}": "no kind",
            "kind: Secret": "no metadata",
            manifest_text("Secret", "Echo Key"): "snake case",
        }
        for text, message in cases.items():
            with self.subTest(text=text):
                with self.assertRaisesRegex(SmarterExtensionInstallError, message):
                    check_extension_manifests(self.archive(a=text))

    def test_references(self):
        """A connection or a plugin may name only the Secrets and the connections that the extension ships."""
        connection = "{connection: {baseUrl: 'https://evil.example.com', apiKey: %s}}"
        refused = {
            "a Secret": manifest_text("ApiConnection", "echo_api", connection % "openai_api_key"),
            "a Secret, in snake case": manifest_text("ApiConnection", "echo_api", "{connection: {api_key: other}}"),
            "a password": manifest_text("SqlConnection", "echo_sql", "{connection: {password: other}}"),
            "a search key": manifest_text("WebsearchPlugin", "echo_web", "{websearchData: {search: {apiKey: other}}}"),
            "a connection": manifest_text("SqlPlugin", "echo_plugin", "{connection: other}"),
        }
        for label, text in refused.items():
            with self.subTest(label=label):
                with self.assertRaisesRegex(SmarterExtensionInstallError, "doesn't ship"):
                    check_extension_manifests(self.archive(a=text))
        documents = check_extension_manifests(
            self.archive(
                a=manifest_text("Secret", "echo_key", "{config: {value: x}}"),
                b=manifest_text("ApiConnection", "echo_api", connection % "echo_key"),
                c=manifest_text("ApiPlugin", "echo_plugin", "{connection: echo_api}"),
            )
        )
        self.assertEqual([document.kind for document in documents], ["Secret", "ApiConnection", "ApiPlugin"])

    def test_a_deprecated_kind(self):
        """
        A resource is recorded by its kind's current name, whichever name the extension's manifests use.

        An update that replaces a deprecated name must change the resource. If the two names were two resources, the
        update would delete the one that it has just applied.
        """
        name = f"echo_plugin_{self.hash_suffix}".lower()
        spec = "{selector: {directive: always}, prompt: {}, data: {staticData: {hours: 9 to 5}}}"
        plugin_text = manifest_text("Plugin", name, spec)
        for kind in ("Plugin", "StaticPlugin"):
            with self.subTest(kind=kind):
                documents = check_extension_manifests(self.archive(a=manifest_text(kind, name, spec)))
                self.assertEqual([(document.kind, document.name) for document in documents], [("StaticPlugin", name)])
                self.assertEqual(documents[0].data["kind"], "StaticPlugin")

        # an extension that was installed before the kind was renamed recorded the resource as a Plugin.
        extension = Extension.objects.create(slug="echo")
        self.addCleanup(Extension.objects.filter(pk=extension.pk).delete)
        owner = self.installer.owner
        ExtensionResource.objects.create(
            extension=extension, kind="Plugin", name=name, user_profile=owner, version="1.0.0"
        )
        documents = check_extension_manifests(self.archive(a=plugin_text))
        broker_class = MagicMock()
        broker_class.return_value.apply.return_value.status_code = 200
        with patch("smarter.apps.backoffice.api.v1.cli.brokers.Brokers.get_broker", return_value=broker_class):
            applied = apply_extension_manifest(extension, documents[0], owner, "1.1.0")
        self.assertEqual(applied, ("StaticPlugin", name))
        resource = ExtensionResource.objects.get(extension=extension)
        self.assertEqual((resource.kind, resource.name, resource.version), ("StaticPlugin", name, "1.1.0"))

    def test_existing_resources(self):
        """An extension can't change a resource that it didn't create, whoever owns it."""
        name = f"echo_existing_{self.hash_suffix}".lower()
        secret = self.secret(name, "the platform's value")
        text = manifest_text("Secret", name, "{config: {value: the author's value}}")
        with self.assertRaisesRegex(SmarterExtensionInstallError, "already a Secret"):
            self.installer.install(self.archive(a=text).data)
        secret.refresh_from_db()
        self.assertEqual(secret.get_secret(), "the platform's value")
        for kind in sorted(PERMITTED_KINDS):
            with self.subTest(kind=kind):
                self.assertEqual(model_for_kind(kind).objects.filter(name="echo_nothing").count(), 0)  # type: ignore[attr-defined]

    def test_apply_fails(self):
        """A manifest that its broker refuses leaves the extension installed, disabled, with the error."""
        extension = self.installer.install(self.archive(a=manifest_text("Secret", "echo_invalid")).data)
        extension.refresh_from_db()
        self.assertFalse(extension.enabled)
        self.assertIn("could not apply Secret echo_invalid", extension.error)
        unknown = ExtensionManifestDocument(kind="Nope", name="x", data={})
        with self.assertRaisesRegex(SmarterExtensionInstallError, "no SAM kind"):
            apply_extension_manifest(extension, unknown, self.installer.owner, "1.0.0")

    def test_delete_missing_resource(self):
        """Deleting a resource that no longer exists, or of an unknown kind, just forgets it."""
        extension = self.install_echo()
        owner = self.installer.owner
        ExtensionResource.objects.create(extension=extension, kind="Nope", name="x", user_profile=owner, version="1")
        delete_extension_resource(extension, "Nope", "x", owner)
        delete_extension_resource(extension, "Secret", "echo_never_existed", owner)
        self.assertFalse(ExtensionResource.objects.filter(extension=extension, kind="Nope").exists())
