"""Test :mod:`smarter.apps.core.platform.services`, the registry of the functions that apps provide to the core apps."""

from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

from smarter.apps.core.platform import services
from smarter.common.exceptions import SmarterConfigurationError
from smarter.lib.unittest.base_classes import SmarterTestBase

DASHBOARD_RESOURCE_DETAIL = "smarter.apps.backoffice.console.resource_detail"
DASHBOARD_CONSOLE_PAGES = "smarter.apps.backoffice.console.console_pages"


class TestRegistry(SmarterTestBase):
    """
    Test how an app registers the function that provides a platform service, and how a core app gets it.

    The registry lets the core apps call other apps without importing them. Only a known service can be provided, and by
    one app; providing the same function again changes nothing. A test that changes the registry patches it with
    ``patch.dict``, so the platform's own providers are restored.
    """

    def test_every_service_is_provided(self):
        """Every service has a provider once Django's apps are ready."""
        self.assertEqual(services.missing_services(), [])

    def test_get_imports_the_provided_function(self):
        """``get()`` returns the function at the dotted path that an app provided."""
        function = services.get(services.RESOLVE_SECRET)
        self.assertEqual(function.__module__, "smarter.apps.core.secret.utils")
        self.assertEqual(function.__name__, "resolve_secret")

    def test_provide_rejects_an_unknown_service(self):
        """An app may provide only the services in SERVICES."""
        with patch.dict(services._service_paths, clear=False):
            with self.assertRaises(SmarterConfigurationError) as context:
                services.provide({"not_a_service": "smarter.apps.example.function"})
        self.assertIn("not a platform service", str(context.exception))

    def test_provide_rejects_a_second_provider(self):
        """Two apps may not provide the same service."""
        with patch.dict(services._service_paths, clear=False):
            with self.assertRaises(SmarterConfigurationError) as context:
                services.provide({services.RESOLVE_SECRET: "smarter.apps.example.resolve_secret"})
        self.assertIn("provided twice", str(context.exception))

    def test_provide_accepts_the_same_provider_again(self):
        """Registering the same path twice, e.g. when ready() runs again, changes nothing."""
        path = services._service_paths[services.RESOLVE_SECRET]
        with patch.dict(services._service_paths, clear=False):
            services.provide({services.RESOLVE_SECRET: path})
            self.assertEqual(services._service_paths[services.RESOLVE_SECRET], path)

    def test_a_missing_service(self):
        """A service that no app provides is reported, and get() raises."""
        with patch.dict(services._service_paths, clear=False):
            del services._service_paths[services.RESOLVE_SECRET]
            self.assertEqual(services.missing_services(), [services.RESOLVE_SECRET])
            with self.assertRaises(SmarterConfigurationError) as context:
                services.get(services.RESOLVE_SECRET)
        self.assertIn("No app provides", str(context.exception))


class TestAccessors(SmarterTestBase):
    """
    Test that a core app can call each platform service as an ordinary function, and gets the right result.

    A core app calls ``services.delete_with_broker()``, for example, and the function that does the work belongs to
    another app. Each test replaces one of those functions with a mock, calls the service, and checks that the mock
    received the arguments and that its result was returned.

    The mock is patched where the function is defined, not in :mod:`smarter.apps.core.platform.services`. That works
    because a service looks its function up on every call.
    """

    def test_chat_session_count(self):
        """The Prompt app counts a user's chat sessions."""
        user_profile = MagicMock()
        with patch("smarter.apps.backoffice.prompt.chat_sessions.chat_session_count", return_value=3) as count:
            self.assertEqual(services.chat_session_count(user_profile), 3)
        count.assert_called_once_with(user_profile)

    def test_delete_journaled_charges(self):
        """The Account app deletes the charges of journaled requests."""
        cutoff = datetime(2000, 1, 15, tzinfo=timezone.utc)
        path = "smarter.apps.core.account.billing.retention.delete_journaled_charges"
        with patch(path, return_value=5) as delete:
            self.assertEqual(services.delete_journaled_charges(cutoff), 5)
        delete.assert_called_once_with(cutoff)

    def test_resource_detail_url(self):
        with patch(f"{DASHBOARD_CONSOLE_PAGES}.resource_detail_url", return_value="/detail/") as function:
            url = services.resource_detail_url("Secret", "secret-abc")
        function.assert_called_once_with("Secret", "secret-abc")
        self.assertEqual(url, "/detail/")

    def test_budget_series_url(self):
        with patch(f"{DASHBOARD_CONSOLE_PAGES}.budget_series_url", return_value="/series/") as function:
            url = services.budget_series_url("guardrail-abc")
        function.assert_called_once_with("guardrail-abc")
        self.assertEqual(url, "/series/")

    def test_manifest_data(self):
        instance = MagicMock()
        reader = MagicMock()
        expected = ({"kind": "Secret"}, "")
        with patch(f"{DASHBOARD_RESOURCE_DETAIL}.manifest_data", return_value=expected) as function:
            result = services.manifest_data("Secret", instance, reader=reader)
        function.assert_called_once_with("Secret", instance, reader=reader)
        self.assertEqual(result, expected)

    def test_console_session(self):
        request = MagicMock()
        session = MagicMock()
        with patch("smarter.apps.backoffice.console.session.views.console_session", return_value=session) as function:
            result = services.console_session(request)
        function.assert_called_once_with(request)
        self.assertIs(result, session)

    def test_dependent_names(self):
        instance = MagicMock()
        reader = MagicMock()
        with patch(f"{DASHBOARD_RESOURCE_DETAIL}.dependent_names", return_value=["LLMClient a"]) as function:
            names = services.dependent_names("Secret", instance, reader=reader)
        function.assert_called_once_with("Secret", instance, reader)
        self.assertEqual(names, ["LLMClient a"])

    def test_delete_with_broker(self):
        instance = MagicMock()
        reader = MagicMock()
        with patch(f"{DASHBOARD_RESOURCE_DETAIL}.delete_with_broker", return_value="in use") as function:
            reason = services.delete_with_broker("Secret", instance, reader=reader)
        function.assert_called_once_with("Secret", instance, reader)
        self.assertEqual(reason, "in use")

    def test_resolve_secret(self):
        user_profile = MagicMock()
        secret = MagicMock()
        with patch("smarter.apps.core.secret.utils.resolve_secret", return_value=secret) as function:
            result = services.resolve_secret("openai_key", user_profile)
        function.assert_called_once_with("openai_key", user_profile)
        self.assertIs(result, secret)
