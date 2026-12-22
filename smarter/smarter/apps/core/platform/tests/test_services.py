"""Test :mod:`smarter.apps.core.platform.services`, the registry of the functions that apps provide to the core apps."""

from unittest.mock import MagicMock, patch

from smarter.apps.core.platform import services
from smarter.common.exceptions import SmarterConfigurationError
from smarter.lib.unittest.base_classes import SmarterTestBase

DASHBOARD_RESOURCE_DETAIL = "smarter.apps.backoffice.dashboard.resource_detail"
DASHBOARD_CONSOLE_PAGES = "smarter.apps.backoffice.dashboard.console_pages"


class TestRegistry(SmarterTestBase):
    """Test :func:`services.provide`, :func:`services.get` and :func:`services.missing_services`."""

    def test_every_service_is_provided(self):
        """Every service has a provider once Django's apps are ready."""
        self.assertEqual(services.missing_services(), [])

    def test_get_imports_the_provided_function(self):
        """Get() returns the function at the dotted path that an app provided."""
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
    """Test that each accessor calls the function that provides its service, with its arguments, and returns its result.

    Each function is patched where it is defined, which works because the accessor looks it up on every call.
    """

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
        with patch("smarter.apps.backoffice.api.web.session.views.console_session", return_value=session) as function:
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
