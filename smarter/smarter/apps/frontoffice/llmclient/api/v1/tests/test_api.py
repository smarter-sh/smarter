"""
Test the LLMClient /api/v1/llm-clients/ endpoints, :mod:`smarter.apps.frontoffice.llmclient.api.v1.views.views`.

See :class:`smarter.lib.unittest.resource_api.ResourceApiTestMixin`.
"""

from http import HTTPStatus
from unittest.mock import PropertyMock, patch

from smarter.apps.backoffice.api.v1.tests.base_class import ApiV1TestBase
from smarter.apps.backoffice.llmtool.models import Extension, PluginMeta
from smarter.apps.core.account.tests.factories import (
    factory_account_teardown,
    mortal_user_factory,
)
from smarter.apps.core.customdomain.models import CustomDomain
from smarter.apps.core.customdomain.tests.base_classes import (
    TestCustomDomainQueuedTasksMixin,
)
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.apps.frontoffice.llmclient.api.v1.urls import (
    LLMClientApiV1ReverseViews as Names,
)
from smarter.apps.frontoffice.llmclient.models import (
    LLMClient,
    LLMClientAPIKey,
    LLMClientExtensions,
    LLMClientHelper,
    LLMClientPlugin,
)
from smarter.apps.frontoffice.llmclient.tests.base_classes import (
    TestLLMClientQueuedTasksMixin,
)
from smarter.lib.unittest.resource_api import ResourceApiTestMixin


class TestLLMClientApi(
    ResourceApiTestMixin, ApiV1TestBase, TestLLMClientQueuedTasksMixin, TestCustomDomainQueuedTasksMixin
):
    """Test the LLMClient api."""

    resource: LLMClient
    model = LLMClient
    reverse_names = Names
    list_view = Names.llmclient_list_view
    view_by_hashed_id = Names.llmclient_view_by_hashed_id
    view_by_id = Names.llmclient_view_by_id
    default_api_by_hashed_id = Names.default_llmclient_api_view_by_hashed_id
    id_kwarg = "llmclient_id"
    resource_name_prefix = "test_llmclient_api"

    @classmethod
    def create_resource(cls, name: str) -> LLMClient:
        return LLMClient.objects.create(name=name, user_profile=cls.user_profile)

    def assert_sub_resource_lists(self):
        for name in (
            Names.llmclient_plugin_list_view_by_id,
            Names.llmclient_api_key_list_view_by_id,
            Names.llmclient_custom_domain_list_view_by_id,
            Names.llmclient_extension_list_view_by_id,
        ):
            with self.subTest(view=name):
                response = self.api_client.get(self.url(name, llmclient_id=self.resource.pk))
                self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:300])

    def assert_sub_resource_views(self):
        cases = {
            Names.llmclient_plugin_view_by_id: {"plugin_id": 999999999},
            Names.llmclient_api_key_view_by_id: {"apikey_id": 999999999},
            Names.llmclient_custom_domain_view_by_id: {"customdomain_id": 999999999},
            Names.llmclient_extension_view_by_id: {"extension_id": 999999999},
        }
        for name, kwargs in cases.items():
            with self.subTest(view=name):
                response = self.api_client.get(self.url(name, llmclient_id=self.resource.pk, **kwargs))
                self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND, response.content[:300])

    def test_sub_resource_lists(self):
        """Test that the lists of the LLMClient's plugins, api keys, custom domains and extensions are returned."""
        self.assert_sub_resource_lists()

    def test_sub_resource_views_not_found(self):
        """Test that an unknown plugin, api key, custom domain or extension of the LLMClient is a 404."""
        self.assert_sub_resource_views()

    def test_custom_domain_attach_and_detach(self):
        """Test that a custom domain is attached to the LLMClient, refused for a second LLMClient, and detached."""
        domain = CustomDomain.objects.create(
            user_profile=self.user_profile,
            aws_hosted_zone_id="Z0000000000TEST",
            domain_name=f"test-{self.hash_suffix}.example.com",
        )
        self.addCleanup(CustomDomain.objects.filter(pk=domain.pk).delete)
        url = self.url(
            Names.llmclient_custom_domain_view_by_id, llmclient_id=self.resource.pk, customdomain_id=domain.pk
        )

        response = self.api_client.post(url)
        self.assertEqual(response.status_code, HTTPStatus.FOUND, response.content[:300])
        self.assertEqual(LLMClient.objects.get(pk=self.resource.pk).custom_domain_id, domain.pk)
        response = self.api_client.get(url)
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:300])
        self.assertEqual(response.json()["domainName"], domain.domain_name)

        other = self.create_resource(f"{self.resource_name_prefix}_{self.hash_suffix}_other")
        other_url = self.url(Names.llmclient_custom_domain_view_by_id, llmclient_id=other.pk, customdomain_id=domain.pk)
        self.assertEqual(self.api_client.post(other_url).status_code, HTTPStatus.CONFLICT)
        self.assertEqual(self.api_client.delete(other_url).status_code, HTTPStatus.NOT_FOUND)

        response = self.api_client.delete(url)
        self.assertEqual(response.status_code, HTTPStatus.FOUND, response.content[:300])
        self.assertIsNone(LLMClient.objects.get(pk=self.resource.pk).custom_domain_id)
        # detaching keeps the domain, whose deletion would cascade to the LLMClient.
        self.assertTrue(CustomDomain.objects.filter(pk=domain.pk).exists())

    def test_custom_domain_of_another_account(self):
        """Another account's custom domain can't be attached, and is answered as one that doesn't exist."""
        user, account, user_profile = mortal_user_factory()
        self.addCleanup(factory_account_teardown, user=user, account=account, user_profile=user_profile)
        domain = CustomDomain.objects.create(
            user_profile=user_profile, domain_name=f"test-foreign-{self.hash_suffix}.example.com"
        )
        self.addCleanup(CustomDomain.objects.filter(pk=domain.pk).delete)
        url = self.url(
            Names.llmclient_custom_domain_view_by_id, llmclient_id=self.resource.pk, customdomain_id=domain.pk
        )
        response = self.api_client.post(url)
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND, response.content[:300])
        self.assertIsNone(LLMClient.objects.get(pk=self.resource.pk).custom_domain_id)

    def test_attaching_a_verified_domain_deploys_the_llmclient_on_it(self):
        """A deployed llmclient is deployed on its custom host when a verified custom domain is attached."""
        domain = CustomDomain.objects.create(
            user_profile=self.user_profile,
            aws_hosted_zone_id="Z0000000000TEST",
            domain_name=f"test-verified-{self.hash_suffix}.example.com",
        )
        self.addCleanup(CustomDomain.objects.filter(pk=domain.pk).delete)
        domain.set_verification_status(CustomDomain.VerificationStatusChoices.VERIFIED)
        llmclient = self.create_resource(f"{self.resource_name_prefix}_{self.hash_suffix}_custom")
        # update(), rather than save(), which would queue a real deployment.
        LLMClient.objects.filter(pk=llmclient.pk).update(deployed=True)
        url = self.url(Names.llmclient_custom_domain_view_by_id, llmclient_id=llmclient.pk, customdomain_id=domain.pk)

        response = self.api_client.post(url)
        self.assertEqual(response.status_code, HTTPStatus.FOUND, response.content[:300])
        self.llmclient_tasks["deploy_custom_api"].delay.assert_called_once_with(llmclient_id=llmclient.pk)

    def test_plugin_view(self):
        """Test that an LLMClient's plugin is returned, refuses invalid data, and is removed."""
        plugin_meta = PluginMeta.objects.create(
            name=f"test_llmclient_api_plugin_{self.hash_suffix}", user_profile=self.user_profile, plugin_class="static"
        )
        self.addCleanup(PluginMeta.objects.filter(pk=plugin_meta.pk).delete)
        llmclient_plugin = LLMClientPlugin.objects.create(llmclient=self.resource, plugin_meta=plugin_meta)
        url = self.url(Names.llmclient_plugin_view_by_id, llmclient_id=self.resource.pk, plugin_id=llmclient_plugin.pk)

        response = self.api_client.get(url)
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:300])

        response = self.api_client.patch(url, data="not json", content_type="application/json")
        self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST, response.content[:300])
        response = self.api_client.patch(url, data={"kind": "NotAPlugin"}, format="json")
        self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST, response.content[:300])

        list_url = self.url(Names.llmclient_plugin_list_view_by_id, llmclient_id=self.resource.pk)
        response = self.api_client.post(list_url, data={"kind": "NotAPlugin"}, format="json")
        self.assertIn(response.status_code, (HTTPStatus.BAD_REQUEST, HTTPStatus.METHOD_NOT_ALLOWED))

        response = self.api_client.delete(url)
        self.assertEqual(response.status_code, HTTPStatus.FOUND, response.content[:300])
        self.assertFalse(LLMClientPlugin.objects.filter(pk=llmclient_plugin.pk).exists())

    def test_api_key_view(self):
        """Test that an LLMClient's api key is returned and removed."""
        token, _ = SmarterAuthToken.objects.create(  # type: ignore[misc]
            user_profile=self.user_profile,
            name=f"test_llmclient_api_key_{self.hash_suffix}",
            user=self.admin_user,
            description="test llmclient api key",
        )
        self.addCleanup(SmarterAuthToken.objects.filter(pk=token.pk).delete)
        # the post route takes an int apikey_id, which can't address a token, whose key is a digest.
        llmclient_api_key = LLMClientAPIKey.objects.create(llmclient=self.resource, api_key=token)

        url = self.url(
            Names.llmclient_api_key_view_by_id, llmclient_id=self.resource.pk, apikey_id=llmclient_api_key.pk
        )
        response = self.api_client.get(url)
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:300])

        response = self.api_client.delete(url)
        self.assertEqual(response.status_code, HTTPStatus.FOUND, response.content[:300])
        self.assertFalse(LLMClientAPIKey.objects.filter(pk=llmclient_api_key.pk).exists())

    def create_extension_link(self) -> LLMClientExtensions:
        """Link a bare Extension to the resource, and delete it after the test."""
        extension = Extension.objects.create(slug=f"test-api-{self.hash_suffix.lower()}", display_name="Test Api")
        self.addCleanup(Extension.objects.filter(pk=extension.pk).delete)
        return LLMClientExtensions.objects.create(llmclient=self.resource, extension=extension)

    def test_extension_view(self):
        """Test that an LLMClient's extension is returned and removed."""
        link = self.create_extension_link()
        url = self.url(Names.llmclient_extension_view_by_id, llmclient_id=self.resource.pk, extension_id=link.pk)
        response = self.api_client.get(url)
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:300])
        self.assertEqual(response.json()["name"], link.extension.slug)
        response = self.api_client.get(
            self.url(Names.llmclient_extension_list_view_by_id, llmclient_id=self.resource.pk)
        )
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:300])
        response = self.api_client.delete(url)
        self.assertEqual(response.status_code, HTTPStatus.FOUND, response.content[:300])
        self.assertFalse(LLMClientExtensions.objects.filter(pk=link.pk).exists())

    def test_get_another_users_llmclient(self):
        """Test that a superuser gets another user's LLMClient, whose owner the view then acts as."""
        llmclient = LLMClient.objects.create(
            name=f"{self.resource_name_prefix}_{self.hash_suffix}_other_owner", user_profile=self.non_admin_user_profile
        )
        response = self.api_client.get(self.url(Names.llmclient_view_by_id, llmclient_id=llmclient.pk))
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:300])

    def test_post_creates_llmclient(self):
        """Test that a valid post creates an LLMClient and redirects to it."""
        name = f"{self.resource_name_prefix}_{self.hash_suffix}_posted"
        url = self.url(Names.llmclient_view_by_id, llmclient_id=self.resource.pk)
        response = self.api_client.post(
            url, data={"name": name, "user_profile_id": self.user_profile.pk}, format="json"
        )
        self.assertEqual(response.status_code, HTTPStatus.FOUND, response.content[:300])
        self.assertTrue(LLMClient.objects.filter(name=name, user_profile=self.user_profile).exists())

    def test_extension_patch_not_allowed(self):
        """Test that an LLMClient's extension can't be patched: the manifest's spec.extensions links them."""
        link = self.create_extension_link()
        url = self.url(Names.llmclient_extension_view_by_id, llmclient_id=self.resource.pk, extension_id=link.pk)
        response = self.api_client.patch(url, data={}, format="json")
        self.assertEqual(response.status_code, HTTPStatus.METHOD_NOT_ALLOWED, response.content[:300])

    def test_default_api_llmclient_not_ready(self):
        """Test that the default api is a 400 when the LLMClient can't be initialized."""
        url = self.url(self.default_api_by_hashed_id, hashed_id=self.resource.hashed_id)
        with patch.object(LLMClientHelper, "ready", new_callable=PropertyMock, return_value=False):
            response = self.api_client.post(url, data={}, format="json")
        self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST, response.content[:300])
        error = response.json()["error"]
        self.assertIn("Could not initialize", error["description"])
        self.assertNotIn("stacktrace", error)

    def test_default_api_requires_authentication(self):
        """Test that the default api is a 403 to an unauthenticated request when the LLMClient requires authentication."""
        url = self.url(self.default_api_by_hashed_id, hashed_id=self.resource.hashed_id)
        # update(), rather than save(), whose signals would deploy it.
        LLMClient.objects.filter(pk=self.resource.pk).update(deployed=True)
        self.addCleanup(LLMClient.objects.filter(pk=self.resource.pk).update, deployed=False)
        with (
            patch.object(LLMClientHelper, "is_authentication_required", new_callable=PropertyMock, return_value=True),
            patch("smarter.apps.frontoffice.llmclient.api.v1.views.base.is_authenticated_request", return_value=False),
        ):
            response = self.api_client.post(url, data={}, format="json")
        self.assertEqual(response.status_code, HTTPStatus.FORBIDDEN, response.content[:300])

    def test_default_api_is_not_found_to_an_anonymous_client_of_an_undeployed_llmclient(self):
        """Test that anonymous clients may prompt deployed LLMClients only."""
        url = self.url(self.default_api_by_hashed_id, hashed_id=self.resource.hashed_id)
        with patch("smarter.apps.frontoffice.llmclient.api.v1.views.base.is_authenticated_request", return_value=False):
            response = self.api_client.post(url, data={}, format="json")
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND, response.content[:300])
        self.assertEqual(response.json()["error"]["errorClass"], "PromptChatApiNotFoundError")

    def test_list(self):
        super().test_list()

    def test_list_with_api_key(self):
        super().test_list_with_api_key()

    def test_get(self):
        super().test_get()

    def test_get_not_found(self):
        super().test_get_not_found()

    def test_post_invalid(self):
        super().test_post_invalid()

    def test_patch(self):
        super().test_patch()

    def test_delete(self):
        super().test_delete()

    def test_default_api_get_and_options(self):
        super().test_default_api_get_and_options()
