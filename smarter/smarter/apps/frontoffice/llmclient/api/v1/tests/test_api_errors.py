"""Test the error responses of the LLMClient /api/v1/llm-clients/ endpoints, :mod:`smarter.apps.frontoffice.llmclient.api.v1.views.views`."""

from functools import partial
from http import HTTPStatus
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.urls import reverse
from rest_framework.test import APIClient, APIRequestFactory, force_authenticate

from smarter.apps.backoffice.api.v1.tests.base_class import ApiV1TestBase
from smarter.apps.backoffice.llmtool.models import Extension, PluginMeta
from smarter.apps.core.customdomain.models import CustomDomain
from smarter.apps.core.customdomain.tests.base_classes import (
    TestCustomDomainQueuedTasksMixin,
)
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.apps.frontoffice.llmclient.api.v1.urls import (
    LLMClientApiV1ReverseViews as Names,
)
from smarter.apps.frontoffice.llmclient.api.v1.views.views import (
    LLMClientView,
)
from smarter.apps.frontoffice.llmclient.manifest.brokers.llmclient import (
    SAMLLMClientBroker,
)
from smarter.apps.frontoffice.llmclient.models import (
    LLMClient,
    LLMClientAPIKey,
    LLMClientExtensions,
    LLMClientPlugin,
)
from smarter.lib.unittest.error_responses import assert_reports_errors, raising


class TestLLMClientApiErrors(ApiV1TestBase, TestCustomDomainQueuedTasksMixin):
    """Test that invalid requests and failing saves or deletes return error responses."""

    def setUp(self):
        super().setUp()
        self.api_client = APIClient()
        self.api_client.force_login(self.admin_user)
        self.addCleanup(self.api_client.logout)
        self.llmclient = LLMClient.objects.create(
            name=f"test_llmclient_api_errors_{self.hash_suffix}", user_profile=self.user_profile
        )
        self.addCleanup(LLMClient.objects.filter(pk=self.llmclient.pk).delete)

    def url(self, name: str, **kwargs) -> str:
        return reverse(f"{Names.namespace}:{name}", kwargs=kwargs or None)

    def assertStatus(self, response, status: int):
        self.assertEqual(response.status_code, status, response.content[:300])

    def test_patch_needs_a_dict(self):
        """Patching an LLMClient with a body that isn't a dict is a bad request."""
        url = self.url(Names.llmclient_view_by_id, llmclient_id=self.llmclient.pk)
        self.assertStatus(self.api_client.patch(url, data=[1, 2], format="json"), HTTPStatus.BAD_REQUEST)

    def test_patch_sets_editable_fields_only(self):
        """A key that isn't an editable field is ignored, and an invalid value is a bad request that saves nothing."""
        url = self.url(Names.llmclient_view_by_id, llmclient_id=self.llmclient.pk)
        data = {"id": 999999999, "save": "not callable", "description": "patched"}
        self.assertStatus(self.api_client.patch(url, data=data, format="json"), HTTPStatus.FOUND)
        self.llmclient.refresh_from_db()
        self.assertEqual(self.llmclient.description, "patched")
        invalid = {"dns_verification_status": "no such status", "description": "not saved"}
        self.assertStatus(self.api_client.patch(url, data=invalid, format="json"), HTTPStatus.BAD_REQUEST)
        self.llmclient.refresh_from_db()
        self.assertEqual(self.llmclient.description, "patched")

    def test_post_of_an_invalid_llmclient_creates_nothing(self):
        url = self.url(Names.llmclient_view_by_id, llmclient_id=self.llmclient.pk)
        name = f"test_llmclient_api_invalid_{self.hash_suffix}"
        data = {"name": name, "user_profile_id": self.user_profile.pk, "dns_verification_status": "no such status"}
        self.assertStatus(self.api_client.post(url, data=data, format="json"), HTTPStatus.BAD_REQUEST)
        self.assertFalse(LLMClient.objects.filter(name=name).exists())

    def test_delete_of_an_llmclient_that_is_in_use(self):
        url = self.url(Names.llmclient_view_by_id, llmclient_id=self.llmclient.pk)
        with patch.object(SAMLLMClientBroker, "has_dependents", return_value=True):
            self.assertStatus(self.api_client.delete(url), HTTPStatus.BAD_REQUEST)
        self.assertTrue(LLMClient.objects.filter(pk=self.llmclient.pk).exists())

    def test_patch_save_failures(self):
        """A failed validation is a bad request, and any other save failure is an internal error."""
        url = self.url(Names.llmclient_view_by_id, llmclient_id=self.llmclient.pk)
        with patch.object(LLMClient, "save", side_effect=ValidationError("invalid")):
            self.assertStatus(
                self.api_client.patch(url, data={"description": "x"}, format="json"), HTTPStatus.BAD_REQUEST
            )
        with patch.object(LLMClient, "save", side_effect=RuntimeError("database down")):
            self.assertStatus(
                self.api_client.patch(url, data={"description": "x"}, format="json"), HTTPStatus.INTERNAL_SERVER_ERROR
            )

    def test_delete_failure(self):
        """A failed delete is an internal error."""
        url = self.url(Names.llmclient_view_by_id, llmclient_id=self.llmclient.pk)
        with patch.object(LLMClient, "delete", side_effect=RuntimeError("database down")):
            self.assertStatus(self.api_client.delete(url), HTTPStatus.INTERNAL_SERVER_ERROR)

    def test_custom_domain_get(self):
        """An LLMClient's custom domain is returned."""
        domain = CustomDomain.objects.create(
            user_profile=self.user_profile,
            aws_hosted_zone_id="Z0000000000TEST",
            domain_name=f"errors-{self.hash_suffix}.example.com",
        )
        self.addCleanup(CustomDomain.objects.filter(pk=domain.pk).delete)
        LLMClient.objects.filter(pk=self.llmclient.pk).update(custom_domain=domain)
        self.addCleanup(LLMClient.objects.filter(pk=self.llmclient.pk).update, custom_domain=None)
        url = self.url(
            Names.llmclient_custom_domain_view_by_id, llmclient_id=self.llmclient.pk, customdomain_id=domain.pk
        )
        response = self.api_client.get(url)
        self.assertStatus(response, HTTPStatus.OK)

    def test_plugin_delete_failure(self):
        """A refused plugin delete is a bad request, and any other failure an internal error."""
        plugin_meta = PluginMeta.objects.create(
            name=f"test_llmclient_api_errors_{self.hash_suffix}", user_profile=self.user_profile, plugin_class="static"
        )
        self.addCleanup(PluginMeta.objects.filter(pk=plugin_meta.pk).delete)
        llmclient_plugin = LLMClientPlugin.objects.create(llmclient=self.llmclient, plugin_meta=plugin_meta)
        url = self.url(Names.llmclient_plugin_view_by_id, llmclient_id=self.llmclient.pk, plugin_id=llmclient_plugin.pk)

        assert_reports_errors(self, partial(self.api_client.delete, url), raising(LLMClientPlugin, "delete"))
        self.assertTrue(LLMClientPlugin.objects.filter(pk=llmclient_plugin.pk).exists())

    def test_api_key_delete_failure(self):
        """A refused api key delete is a bad request, and any other failure an internal error."""
        token, _ = SmarterAuthToken.objects.create(  # type: ignore[misc]
            user_profile=self.user_profile,
            name=f"test_llmclient_api_errors_{self.hash_suffix}",
            user=self.admin_user,
            description="test llmclient api key",
        )
        self.addCleanup(SmarterAuthToken.objects.filter(pk=token.pk).delete)
        llmclient_api_key = LLMClientAPIKey.objects.create(llmclient=self.llmclient, api_key=token)
        url = self.url(
            Names.llmclient_api_key_view_by_id, llmclient_id=self.llmclient.pk, apikey_id=llmclient_api_key.pk
        )
        assert_reports_errors(self, partial(self.api_client.delete, url), raising(LLMClientAPIKey, "delete"))
        self.assertTrue(LLMClientAPIKey.objects.filter(pk=llmclient_api_key.pk).exists())

    def test_extension_delete_failure(self):
        """A refused extension delete is a bad request, and any other failure an internal error."""
        extension = Extension.objects.create(slug="test-api-errors", display_name="Test Api Errors")
        self.addCleanup(Extension.objects.filter(pk=extension.pk).delete)
        link = LLMClientExtensions.objects.create(llmclient=self.llmclient, extension=extension)
        url = self.url(Names.llmclient_extension_view_by_id, llmclient_id=self.llmclient.pk, extension_id=link.pk)
        assert_reports_errors(self, partial(self.api_client.delete, url), raising(LLMClientExtensions, "delete"))
        self.assertTrue(LLMClientExtensions.objects.filter(pk=link.pk).exists())

    def call_view(self, view_class, method: str, data=None, **kwargs):
        """Call a view directly, for the handlers that no url routes to with these arguments."""
        request = getattr(APIRequestFactory(), method)("/api/v1/llm-clients/", data=data, format="json")
        force_authenticate(request, user=self.admin_user)
        request.user = self.admin_user
        response = view_class.as_view()(request, **kwargs)
        if hasattr(response, "render"):
            response.render()
        return response

    def test_llmclient_view_without_an_llmclient(self):
        """Getting or patching without an LLMClient is not found."""
        self.assertStatus(self.call_view(LLMClientView, "get"), HTTPStatus.NOT_FOUND)
        self.assertStatus(self.call_view(LLMClientView, "patch", data={"description": "x"}), HTTPStatus.NOT_FOUND)

    def test_llmclient_view_queryset(self):
        view = LLMClientView()
        view.llmclient = self.llmclient
        self.assertEqual(list(view.get_queryset()), [self.llmclient])
