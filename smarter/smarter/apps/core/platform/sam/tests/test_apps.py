"""Test :mod:`smarter.apps.core.platform.sam.apps`, the SAM resource apps' feature flags."""

from smarter_types import SAMKinds

from smarter.apps.backoffice.guardrail import urls as guardrail_urls
from smarter.apps.backoffice.guardrail.const import namespace as guardrail_namespace
from smarter.apps.backoffice.guardrail.urls import GuardrailReverseNames
from smarter.apps.core.platform.sam.apps import (
    CORE_APPS,
    CORE_KINDS,
    SAM_APPS,
    SamAppUrls,
    SAMKindDisabledError,
    app_env_name,
    app_is_enabled,
    app_label,
    app_setting,
    get_sam_app,
    kind_is_enabled,
    raise_if_kind_disabled,
    reverse_if_enabled,
    sam_app_of_kind,
    sam_app_urlpatterns,
)
from smarter.apps.core.secret import urls as secret_urls
from smarter.apps.core.secret.const import namespace as secret_namespace
from smarter.common.conf import smarter_settings
from smarter.common.conf.settings import Settings
from smarter.common.mixins.helper_mixin import SmarterReadyState
from smarter.lib.unittest.base_classes import SmarterTestBase

APPS_URLS = [
    SamAppUrls("app_guardrail_enable", "Guardrail", "guardrail/", guardrail_urls, guardrail_namespace),
    SamAppUrls("app_secret_enable", "Secret", "secret/", secret_urls, secret_namespace),
]


def disabled(*settings: str) -> Settings:
    """Return a copy of ``smarter_settings`` with these flags false."""
    update = {}
    for setting in settings:
        update[setting] = False
    return smarter_settings.model_copy(update=update)


class TestSamApps(SmarterTestBase):
    """
    Test the table of SAM apps: which app owns each kind, and the setting that enables it.

    Every kind is either a core kind, which is always enabled, or belongs to exactly one app, whose flag is a setting
    that defaults to true. Looking up a disabled kind raises an error that names the environment variable to set.
    :func:`disabled` returns a copy of the settings with some flags off.
    """

    def test_every_kind_has_one_owner(self):
        """Test that every SAM kind is either a core kind or the kind of exactly one SAM app."""
        for kind in SAMKinds.all():
            owners = []
            for sam_app in SAM_APPS:
                app_kinds = [app_kind.value for app_kind in sam_app.kinds]
                if kind in app_kinds:
                    owners.append(sam_app.name)
            with self.subTest(kind=kind):
                if kind in CORE_KINDS:
                    self.assertEqual(owners, [])
                else:
                    self.assertEqual(len(owners), 1, owners)

    def test_every_flag_is_a_setting_that_defaults_to_true(self):
        """Test that each app's flag is a Settings field, true by default, and named after the app."""
        for sam_app in SAM_APPS:
            setting = app_setting(sam_app)
            with self.subTest(app=sam_app.name):
                self.assertEqual(setting, f"app_{app_label(sam_app)}_enable")
                self.assertIs(Settings.model_fields[setting].default, True)
                self.assertTrue(app_is_enabled(sam_app))
                self.assertIs(get_sam_app(setting), sam_app)

    def test_apps_come_from_smarter_types(self):
        """The apps are smarter-types' apps, less the core apps, whose kinds are always enabled."""
        expected = tuple(sam_app for sam_app in SAMKinds.apps() if sam_app.name not in CORE_APPS)
        self.assertEqual(SAM_APPS, expected)
        for name in CORE_APPS:
            self.assertIn(name, [sam_app.name for sam_app in SAMKinds.apps()])
        self.assertEqual(
            CORE_KINDS,
            {
                SAMKinds.ACCOUNT.value,
                SAMKinds.USER.value,
                SAMKinds.BUDGET.value,
                SAMKinds.PROMPT.value,
                SAMKinds.AUTH_TOKEN_V2.value,
                SAMKinds.AUTH_TOKEN.value,
            },
        )
        llmtool = get_sam_app("app_llmtool_enable")
        self.assertEqual(app_label(llmtool), "llmtool")
        self.assertIn(SAMKinds.FILE_LIBRARY_PLUGIN, llmtool.kinds)

    def test_env_name(self):
        self.assertEqual(app_env_name(get_sam_app("app_guardrail_enable")), "SMARTER_APP_GUARDRAIL_ENABLE")

    def test_get_sam_app_unknown(self):
        with self.assertRaises(KeyError):
            get_sam_app("enable_nothing")

    def test_sam_app_of_kind(self):
        """Test that the lookup by kind ignores case, and that a core or unknown kind has no app."""
        self.assertEqual(sam_app_of_kind("SqlPlugin").name, "LLMTool")  # type: ignore[union-attr]
        self.assertEqual(sam_app_of_kind("customdomain").name, "CustomDomain")  # type: ignore[union-attr]
        self.assertIsNone(sam_app_of_kind(SAMKinds.ACCOUNT.value))
        self.assertIsNone(sam_app_of_kind("NoSuchKind"))

    def test_kind_is_enabled(self):
        settings = disabled("app_guardrail_enable")
        self.assertFalse(kind_is_enabled("Guardrail", settings))
        self.assertTrue(kind_is_enabled("Secret", settings))
        self.assertTrue(kind_is_enabled(SAMKinds.USER.value, settings))
        self.assertTrue(kind_is_enabled("Guardrail"))

    def test_raise_if_kind_disabled(self):
        """Test that a disabled kind raises, with the environment variable that enables it."""
        settings = disabled("app_llmtool_enable")
        with self.assertRaises(SAMKindDisabledError) as context:
            raise_if_kind_disabled(SAMKinds.STATIC_PLUGIN.value, settings)
        self.assertIn("SMARTER_APP_LLMTOOL_ENABLE=true", str(context.exception))
        raise_if_kind_disabled(SAMKinds.STATIC_PLUGIN.value)
        raise_if_kind_disabled(SAMKinds.PROMPT.value, settings)

    def test_reverse_if_enabled(self):
        url = reverse_if_enabled(
            "app_guardrail_enable", GuardrailReverseNames.namespace, GuardrailReverseNames.listview
        )
        self.assertIsInstance(url, str)


class TestSamAppUrlpatterns(SmarterTestBase):
    """
    Test that only the enabled SAM apps' urls are mounted, and that a disabled app is logged.

    The message explains how to enable the app, and names the module that mounts the urls. The tests pass settings with
    some flags off, because the platform's real url patterns are built at import.
    """

    def test_all_enabled(self):
        patterns = sam_app_urlpatterns(smarter_settings, APPS_URLS, "test urls")
        namespaces = [pattern.namespace for pattern in patterns]
        self.assertEqual(namespaces, [guardrail_namespace, secret_namespace])

    def test_one_disabled(self):
        """Test that a false flag leaves out that app's urls, and logs how to enable them."""
        settings = disabled("app_guardrail_enable")
        with self.assertLogs("smarter.apps.core.platform.sam.apps", level="INFO") as logs:
            patterns = sam_app_urlpatterns(settings, APPS_URLS, "test urls")
        namespaces = [pattern.namespace for pattern in patterns]
        self.assertEqual(namespaces, [secret_namespace])
        output = "\n".join(logs.output)
        self.assertIn("Guardrail test urls is", output)
        self.assertIn("SMARTER_APP_GUARDRAIL_ENABLE=true", output)

    def test_logs_are_named_after_the_caller(self):
        """Each READY line names the module that mounts the urls, not this helper."""
        with self.assertLogs("smarter.apps.core.platform.sam.apps", level="DEBUG") as logs:
            sam_app_urlpatterns(smarter_settings, APPS_URLS, "test urls")
        ready = [
            record.getMessage() for record in logs.records if f"is {SmarterReadyState.READY}" in record.getMessage()
        ]
        self.assertEqual(len(ready), 2)
        for message in ready:
            self.assertIn(__name__, message)
            self.assertNotIn("sam_app_urlpatterns", message)
        self.assertTrue(all(record.pathname == __file__ for record in logs.records))

    def test_all_disabled(self):
        settings = disabled("app_guardrail_enable", "app_secret_enable")
        patterns = sam_app_urlpatterns(settings, APPS_URLS, "test urls")
        self.assertEqual(patterns, [])
