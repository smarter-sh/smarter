"""
Test the Prompt dashboard views: the React list of LLMClients, its list, clone, delete and rename api, the LLMClient manifest page, and the sandbox, prompt workbench and config pages.

See :class:`smarter.tests.resource_views.ResourceViewsTestMixin`.
"""

import secrets
import time
from http import HTTPStatus
from unittest.mock import MagicMock, call, patch
from urllib.parse import urlparse

import jwt
import yaml
from django.contrib.auth.models import AnonymousUser
from django.http import HttpResponse
from django.test import RequestFactory, override_settings
from pydantic import ValidationError

from smarter.apps.backoffice.console.dependency_tree import SAMDependencyTreeNode
from smarter.apps.backoffice.guardrail.models import Guardrail
from smarter.apps.backoffice.guardrail.urls import GuardrailReverseNames
from smarter.apps.backoffice.prompt.api.web.urls import PromptApiWebReverseNames
from smarter.apps.backoffice.prompt.contract.const import (
    CHAT_CONTRACT_V2_CAPABILITY,
    PUBLIC_META_DATA_FIELDS,
    VERBOSE_PARAMETER,
)
from smarter.apps.backoffice.prompt.contract.models import (
    PromptChatApiConfigResponse,
    PromptChatApiConfigResponseV1,
    PromptChatApiErrorResponse,
)
from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.backoffice.prompt.urls import PromptReverseNames
from smarter.apps.backoffice.prompt.views.detailviews.architecture_contract import (
    LLMClientArchitecture,
)
from smarter.apps.backoffice.prompt.views.detailviews.prompt_config_view import (
    PromptConfigView,
)
from smarter.apps.backoffice.prompt.views.detailviews.prompt_deployment_view import (
    OWNERSHIP_DOCS_URL,
    DeploymentApiError,
    LLMClientDeploymentApiKeyCreateView,
)
from smarter.apps.backoffice.prompt.views.detailviews.prompt_workbench_view import (
    SmarterChatappViewError,
    SmarterPromptSession,
)
from smarter.apps.core.account.tests.factories import (
    admin_user_factory,
    mortal_user_factory,
    platform_staff_profile_factory,
)
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.apps.core.drf.urls import AuthTokenReverseNames
from smarter.apps.core.secret.models import Secret
from smarter.apps.core.secret.tests.factories import secret_factory
from smarter.apps.frontoffice.llmclient.caching import (
    invalidate_all_cached_llmclients_for_user_profile,
)
from smarter.apps.frontoffice.llmclient.end_users import end_user_key
from smarter.apps.frontoffice.llmclient.models import (
    LLMClient,
    LLMClientAPIKey,
    LLMClientGuardrails,
    LLMClientHelper,
)
from smarter.apps.frontoffice.llmclient.views.deployment_contract import (
    ApiKeyActionResponse,
    CreateApiKeyRequest,
    LLMClientDeploymentPage,
)
from smarter.common.conf import smarter_settings
from smarter.lib import json
from smarter.lib.django.shortcuts import reverse
from smarter.lib.logging import mask_session_keys
from smarter.lib.logging.redis_log_handler import session_key_context
from smarter.tests.resource_views import (
    ResourceViewsTestMixin,
    assert_console_page,
    assert_no_resource,
    resource_api_url,
)

PLATFORM_HOST = urlparse(smarter_settings.environment_platform_url).netloc
DEPLOYMENT_VIEW_MODULE = "smarter.apps.backoffice.prompt.views.detailviews.prompt_deployment_view"


class TestPromptViews(ResourceViewsTestMixin, TestAccountMixin):
    """Test the Prompt dashboard views, whose resource is an LLMClient."""

    model = LLMClient
    resource: LLMClient
    reverse_names = PromptReverseNames
    web_reverse_names = PromptApiWebReverseNames
    id_kwarg = "llmclient_id"
    invalidate_cache = staticmethod(invalidate_all_cached_llmclients_for_user_profile)
    resource_name_prefix = "test_prompt_views"
    detail_view_name = "manifest_by_hashed_id"

    @classmethod
    def create_resource(cls, name: str) -> LLMClient:
        # shared, as the tests of what a colleague sees expect.
        return LLMClient.objects.create(
            name=name, user_profile=cls.user_profile, sharing=LLMClient.SharingChoices.SHARED
        )

    def test_web_api_paths(self):
        """Test that the list page's endpoints are in the web console's api, with the actions beside listview/."""
        self.assertEqual(self.web_url("listview_all"), "/api/web/prompt/listview/")
        self.assertEqual(self.web_url("listview", ownership_filter="owned"), "/api/web/prompt/listview/owned/")
        self.assertEqual(self.web_id_url("clone", 1, new_name="x"), "/api/web/prompt/clone/1/x/")
        self.assertEqual(self.web_id_url("rename", 1, new_name="x"), "/api/web/prompt/rename/1/x/")
        self.assertEqual(self.web_id_url("delete", 1), "/api/web/prompt/delete/1/")

    def test_workbench_endpoints_are_in_the_web_api(self):
        """Test that the workbench's endpoints are in the web console's api, and gone from /workbench/."""
        hashed_id = self.resource.hashed_id
        web_api = f"/api/web/prompt/llm-clients/{hashed_id}/"
        endpoints = {
            "manifest_editor_by_hashed_id": ("manifest/", "manifest/editor/"),
            "architecture_by_hashed_id": ("architecture/", "architecture/"),
            "deployment_by_hashed_id": ("deployment/", "deployment/"),
            "deployment_api_key_create_by_hashed_id": ("deployment/api-keys/create/", "deployment/api-keys/create/"),
            "deployment_api_key_attach_by_hashed_id": ("deployment/api-keys/attach/", "deployment/api-keys/attach/"),
            "deployment_api_key_detach_by_hashed_id": ("deployment/api-keys/detach/", "deployment/api-keys/detach/"),
        }
        for name, (path, old_path) in endpoints.items():
            with self.subTest(endpoint=name):
                self.assertEqual(self.web_url(name, hashed_id=hashed_id), web_api + path)
                self.assertFalse(hasattr(PromptReverseNames, name))
                old_url = f"/workbench/llm-clients/{hashed_id}/{old_path}"
                self.assertEqual(self.client.get(old_url).status_code, HTTPStatus.NOT_FOUND, old_url)

    def test_list_api_pending_filter(self):
        """Test that ?filter=pending lists only the LLMClients that aren't deployed, as the dashboard counts them."""
        deployed = self.throwaway("deployed")
        pending = self.throwaway("pending")
        LLMClient.objects.filter(pk=deployed.pk).update(deployed=True)
        LLMClient.objects.filter(pk=pending.pk).update(deployed=False)
        names = self.listed("owned", filter="pending", invalidate_cache="true", page_size=100)
        self.assertIn(pending.name, names)
        self.assertNotIn(deployed.name, names)
        self.assertIn(deployed.name, self.listed("owned", invalidate_cache="true", page_size=100))

        url = self.web_url("listview", ownership_filter="owned") + "?filter=pending&invalidate_cache=true"
        pagination = self.post(url)["pagination"]
        self.assertEqual((pagination["filter"], pagination["filters"]), ("pending", ["pending"]))

    def test_config_other_account(self):
        """Test that another account's admin cannot read the LLMClient's configuration."""
        other_admin_user, _, _ = admin_user_factory()
        # admin_user_factory() users are superusers, who may read every account's resources.
        other_admin_user.is_superuser = False
        other_admin_user.save()
        self.client.force_login(other_admin_user)
        response = self.client.post(self.url("config_by_hashed_id", hashed_id=self.resource.hashed_id))
        self.assertIn(response.status_code, (HTTPStatus.FORBIDDEN, HTTPStatus.NOT_FOUND), response.content[:300])

    def test_sandbox(self):
        """Test that the sandbox url, which only provides the base url of the workbench pages, is a 404."""
        response = self.client.get(self.url("sandbox_by_hashed_id", hashed_id=self.resource.hashed_id))
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)

    def test_config(self):
        """Test that the config api returns the LLMClient's configuration to a POST, and refuses a GET."""
        url = self.url("config_by_hashed_id", hashed_id=self.resource.hashed_id)
        response = self.client.post(url)
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        self.assertEqual(self.client.get(url).status_code, HTTPStatus.METHOD_NOT_ALLOWED)

    def test_workbench(self):
        """
        The workbench is the console's page, which configures it from the hashed id and its session.

        Its chat reads the configuration from the public api, beside the LLMClient's prompt api.
        """
        assert_console_page(self, self.url("chat_by_hashed_id", hashed_id=self.resource.hashed_id))
        api = f"/api/v1/llm-clients/{self.resource.hashed_id}/"
        self.assertEqual(urlparse(self.resource.url_chat_config).path, api + "config/")
        self.assertEqual(urlparse(self.resource.url_llmclient).path, api + "prompt/")

    def test_manifest_editor(self):
        """Test that the manifest editor's data is the LLMClient's manifest, as JSON."""
        response = self.client.get(self.web_url("manifest_editor_by_hashed_id", hashed_id=self.resource.hashed_id))
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        self.assertEqual(response["Content-Type"], "application/json")
        manifest = yaml.safe_load(response.json()["manifest"])
        self.assertEqual(manifest["kind"], "LLMClient")
        self.assertEqual(manifest["metadata"]["name"], self.resource.name)
        # an ordinary page of the console, which no frame may display.
        self.assertEqual(response["X-Frame-Options"], "DENY")

    def manifest_statuses(self, llmclient: LLMClient) -> tuple[int, int]:
        """
        GET the LLMClient from the resource api and the workbench's manifest endpoint, as the signed-in user.

        The console's manifest page and workbench show Page not found when the resource api answers 404.
        """
        resource = self.client.get(resource_api_url(llmclient.record_locator))
        endpoint = self.client.get(self.web_url("manifest_editor_by_hashed_id", hashed_id=llmclient.hashed_id))
        return resource.status_code, endpoint.status_code

    def test_manifest_of_another_account_is_not_found(self):
        """A user may not read the manifest of another account's LLMClient: both routes answer 404, as for an unknown id."""
        other_user, other_account, _ = mortal_user_factory()
        # not factory_account_teardown(), which would delete every test account, this class's too.
        self.addCleanup(other_account.delete)
        self.addCleanup(other_user.delete)
        self.client.force_login(other_user)
        self.assertEqual(self.manifest_statuses(self.resource), (HTTPStatus.NOT_FOUND, HTTPStatus.NOT_FOUND))

    def test_manifest_of_a_colleague(self):
        """A user may read the manifest of an LLMClient of their own account."""
        self.client.force_login(self.non_admin_user)
        self.assertEqual(self.manifest_statuses(self.resource), (HTTPStatus.OK, HTTPStatus.OK))

    def test_manifest_of_a_staff_only_llmclient(self):
        """Only the platform's staff may read the manifest of a staff-only LLMClient, as the resource api decides."""
        staff_only = self.throwaway("staff")
        assert isinstance(staff_only, LLMClient)
        LLMClient.objects.filter(pk=staff_only.pk).update(staff_only=True)
        self.client.force_login(self.non_admin_user)
        self.assertEqual(self.manifest_statuses(staff_only), (HTTPStatus.NOT_FOUND, HTTPStatus.NOT_FOUND))
        self.client.force_login(self.admin_user)
        profile = platform_staff_profile_factory(self.admin_user)
        self.addCleanup(profile.delete)
        self.assertEqual(self.manifest_statuses(staff_only), (HTTPStatus.OK, HTTPStatus.OK))

    def test_manifest_editor_not_found(self):
        """Test that the manifest editor's data is a 404 for an unknown LLMClient."""
        unknown = LLMClient(id=999999999)
        response = self.client.get(self.web_url("manifest_editor_by_hashed_id", hashed_id=unknown.hashed_id))
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)

    def test_architecture(self):
        """Test that the architecture is the LLMClient's tree, as JSON: each resource with its owner and manifest page."""
        guardrail = Guardrail.objects.create(
            user_profile=self.user_profile,
            name=f"{self.resource.name}_guardrail",
            description="test",
            version="1.0.0",
            stage="both",
            category="pii",
        )
        self.addCleanup(Guardrail.objects.filter(pk=guardrail.pk).delete)
        LLMClientGuardrails.objects.create(llmclient=self.resource, guardrail=guardrail)
        self.addCleanup(LLMClientGuardrails.objects.filter(llmclient=self.resource).delete)

        response = self.client.get(self.web_url("architecture_by_hashed_id", hashed_id=self.resource.hashed_id))
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        self.assertEqual(response["Content-Type"], "application/json")
        self.assertIn("no-cache", response["Cache-Control"])
        architecture = LLMClientArchitecture.model_validate(response.json())
        tree = architecture.tree
        self.assertIsInstance(tree, SAMDependencyTreeNode)
        self.assertEqual((tree.kind, tree.name), ("LLMClient", self.resource.name))
        self.assertEqual(tree.recordLocator, self.resource.record_locator)
        self.assertEqual(tree.url, self.url("manifest_by_hashed_id", hashed_id=self.resource.hashed_id))
        assert tree.owner is not None
        self.assertIn(self.admin_user.username, tree.owner)

        guardrails = [child for child in tree.children if child.kind == "Guardrail"]
        self.assertEqual([child.name for child in guardrails], [guardrail.name])
        guardrail_owner = guardrails[0].owner
        assert guardrail_owner is not None
        self.assertIn(self.admin_user.username, guardrail_owner)
        guardrail_url = guardrails[0].url
        assert guardrail_url is not None
        self.assertTrue(guardrail_url.startswith("/guardrail/"), guardrail_url)

        links = response.json()["links"]
        self.assertEqual(set(links), {"guardrailsUrl", "pluginsUrl", "extensionsUrl", "mcpClientsUrl", "apiKeysUrl"})
        self.assertEqual(
            links["guardrailsUrl"], reverse(GuardrailReverseNames.namespace, GuardrailReverseNames.listview)
        )
        self.assertEqual(links["apiKeysUrl"], reverse(AuthTokenReverseNames.namespace, AuthTokenReverseNames.listview))
        self.assertTrue(all(url.startswith("/") for url in links.values()), links)

    def test_architecture_styled(self):
        """Test that the architecture says whether the LLMClient's manifest styles its chat."""
        original = LLMClient.objects.get(pk=self.resource.pk).styles
        self.addCleanup(LLMClient.objects.filter(pk=self.resource.pk).update, styles=original)
        url = self.web_url("architecture_by_hashed_id", hashed_id=self.resource.hashed_id)

        LLMClient.objects.filter(pk=self.resource.pk).update(styles={})
        self.assertFalse(self.client.get(url).json()["styled"])
        LLMClient.objects.filter(pk=self.resource.pk).update(styles={"googleFont": "Inter"})
        self.assertTrue(self.client.get(url).json()["styled"])

    def test_architecture_api_key(self):
        """Test that the LLMClient's api key is an AuthToken child of the tree's root, once it is attached."""
        self.detach_api_keys()
        LLMClientAPIKey.detach(self.resource)
        url = self.web_url("architecture_by_hashed_id", hashed_id=self.resource.hashed_id)
        kinds = [
            child.kind for child in LLMClientArchitecture.model_validate(self.client.get(url).json()).tree.children
        ]
        self.assertNotIn("AuthToken", kinds)

        api_key = self.api_key("architecture")
        LLMClientAPIKey.objects.create(llmclient=self.resource, api_key=api_key)
        tree = LLMClientArchitecture.model_validate(self.client.get(url).json()).tree
        api_keys = [child for child in tree.children if child.kind == "AuthToken"]
        self.assertEqual([child.name for child in api_keys], [api_key.name])
        self.assertEqual(api_keys[0].icon, "key")

    def test_architecture_is_get_only(self):
        """Test that the architecture refuses a POST."""
        response = self.client.post(self.web_url("architecture_by_hashed_id", hashed_id=self.resource.hashed_id))
        self.assertEqual(response.status_code, HTTPStatus.METHOD_NOT_ALLOWED)

    def test_architecture_not_found(self):
        """Test that the architecture is a 404 for an unknown LLMClient, and for another account's."""
        unknown = LLMClient(id=999999999)
        response = self.client.get(self.web_url("architecture_by_hashed_id", hashed_id=unknown.hashed_id))
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)
        self.assertEqual(response.json(), {"error": "LLMClient not found."})

        other_admin_user, other_account, other_user_profile = admin_user_factory()
        # cleanups run last first: the user profile, then the user, then the account.
        self.addCleanup(other_account.delete)
        self.addCleanup(other_admin_user.delete)
        self.addCleanup(other_user_profile.delete)
        other_admin_user.is_superuser = False
        other_admin_user.save()
        self.client.force_login(other_admin_user)
        response = self.client.get(self.web_url("architecture_by_hashed_id", hashed_id=self.resource.hashed_id))
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)

    def get_deployment(self):
        """GET the deployment page's data, validated by its contract."""
        response = self.client.get(self.web_url("deployment_by_hashed_id", hashed_id=self.resource.hashed_id))
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        data = response.json()
        LLMClientDeploymentPage.model_validate(data)
        return data

    def test_deployment(self):
        """Test that the deployment page's data is JSON, in its workbench mode, whatever the endpoints page's switch."""
        LLMClient.objects.filter(pk=self.resource.pk).update(deployed=True)
        self.addCleanup(LLMClient.objects.filter(pk=self.resource.pk).update, deployed=False)
        with patch("smarter.apps.frontoffice.llmclient.views.endpoints.waffle.switch_is_active", return_value=False):
            response = self.client.get(self.web_url("deployment_by_hashed_id", hashed_id=self.resource.hashed_id))
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        self.assertEqual(response["Content-Type"], "application/json")
        page = response.json()
        LLMClientDeploymentPage.model_validate(page)
        self.assertEqual(page["mode"], "workbench")
        self.assertTrue(page["deployed"])
        self.assertEqual(page["llmclient"]["url"], self.resource.default_url.rstrip("/"))
        self.assertIn("no-cache", response["Cache-Control"])

    def test_deployment_is_get_only(self):
        """Test that the deployment page refuses a POST: its api key actions have their own urls."""
        response = self.client.post(self.web_url("deployment_by_hashed_id", hashed_id=self.resource.hashed_id))
        self.assertEqual(response.status_code, HTTPStatus.METHOD_NOT_ALLOWED)

    def test_deployment_shows_the_owner_to_the_owner(self):
        """Test that the deployment page shows the LLMClient's owner, to a user who may change it."""
        ownership = self.get_deployment()["ownership"]
        self.assertTrue(ownership["canEdit"])
        self.assertIn(self.admin_user.username, ownership["owner"])

    def test_deployment_explains_cloning_to_a_user_who_is_not_the_owner(self):
        """Test that the deployment page tells a user who may not change the LLMClient where to clone it."""
        self.client.force_login(self.non_admin_user)
        ownership = self.get_deployment()["ownership"]
        self.assertFalse(ownership["canEdit"])
        self.assertIn(self.admin_user.username, ownership["owner"])
        self.assertEqual(ownership["llmclientListUrl"], self.url("listview"))
        self.assertEqual(ownership["ownershipDocsUrl"], OWNERSHIP_DOCS_URL)

    def test_deployment_of_an_llmclient_that_is_not_deployed(self):
        """Test that the deployment page tells how to deploy an LLMClient that isn't deployed."""
        LLMClient.objects.filter(pk=self.resource.pk).update(deployed=False)
        page = self.get_deployment()
        self.assertFalse(page["deployed"])
        self.assertEqual(page["snippets"]["deployCommand"], f"smarter deploy llmclient {self.resource.name}")

    def test_deployment_not_found(self):
        """Test that the deployment page is a 404 for an unknown LLMClient, and for another account's."""
        unknown = LLMClient(id=999999999)
        response = self.client.get(self.web_url("deployment_by_hashed_id", hashed_id=unknown.hashed_id))
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)
        response = self.client.get(self.web_url("deployment_by_hashed_id", hashed_id="not-a-hashed-id"))
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)

        other_admin_user, _, _ = admin_user_factory()
        other_admin_user.is_superuser = False
        other_admin_user.save()
        self.client.force_login(other_admin_user)
        response = self.client.get(self.web_url("deployment_by_hashed_id", hashed_id=self.resource.hashed_id))
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)
        response = self.api_key_action("detach")
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)
        self.assertEqual(response.json()["code"], "not_found")

    def api_key_action(self, action: str, body=None, hashed_id: str = ""):
        """POST one of the deployment page's api key actions: create, attach or detach."""
        name = f"deployment_api_key_{action}_by_hashed_id"
        url = self.web_url(name, hashed_id=hashed_id or self.resource.hashed_id)
        return self.client.post(url, data=json.dumps(body or {}), content_type="application/json")

    def api_key(self, name: str) -> SmarterAuthToken:
        """An api key of the admin user, deleted after the test."""
        api_key, _ = SmarterAuthToken.objects.create(
            user=self.admin_user, user_profile=self.user_profile, name=f"{name}_{secrets.token_hex(4)}"
        )
        self.addCleanup(SmarterAuthToken.objects.filter(pk=api_key.pk).delete)
        return api_key

    def detach_api_keys(self):
        self.addCleanup(LLMClientAPIKey.detach, self.resource)

    def test_deployment_api_key_urls(self):
        """Test that the page's api key section names its actions' urls, beside the page's own."""
        api_keys = self.get_deployment()["apiKeys"]
        base = f"/api/web/prompt/llm-clients/{self.resource.hashed_id}/deployment/api-keys/"
        self.assertEqual(
            (api_keys["createUrl"], api_keys["attachUrl"], api_keys["detachUrl"]),
            (f"{base}create/", f"{base}attach/", f"{base}detach/"),
        )

    def test_deployment_lists_attaches_and_detaches_api_keys(self):
        """Test that the deployment page lists the account's api keys, attaches one in place of another, and detaches it."""
        self.detach_api_keys()
        first, second = self.api_key("first"), self.api_key("second")
        api_keys = self.get_deployment()["apiKeys"]
        names = [api_key["name"] for api_key in api_keys["apiKeys"]]
        self.assertIn(first.name, names)
        self.assertIn(second.name, names)
        self.assertIsNone(api_keys["attached"])
        self.assertTrue(api_keys["canManage"])
        self.assertTrue(api_keys["canCreate"])

        response = self.api_key_action("attach", {"keyId": str(first.key_id)})
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        data = ApiKeyActionResponse.model_validate(response.json())
        self.assertIsNone(data.new_api_key)
        assert data.page.api_keys is not None
        assert data.page.api_keys.attached is not None
        self.assertEqual(data.page.api_keys.attached.name, first.name)
        self.assertTrue(data.page.authenticated)
        self.assertIn("Authorization: Token <YOUR-API-KEY>", data.page.snippets.prompt_command)
        self.assertTrue(LLMClient.objects.get(pk=self.resource.pk).is_authentication_required)

        # one api key: attaching another detaches the first.
        self.api_key_action("attach", {"keyId": str(second.key_id)})
        self.assertEqual(
            list(LLMClientAPIKey.objects.filter(llmclient=self.resource).values_list("api_key", flat=True)),
            [second.pk],
        )

        response = self.api_key_action("detach")
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertIsNone(response.json()["page"]["apiKeys"]["attached"])
        self.assertFalse(LLMClientAPIKey.objects.filter(llmclient=self.resource).exists())
        self.assertFalse(LLMClient.objects.get(pk=self.resource.pk).is_authentication_required)

    def test_deployment_creates_an_api_key(self):
        """Test that the deployment page creates an api key, returns its secret once, and attaches it."""
        self.detach_api_keys()
        name = f"test_deployment_{secrets.token_hex(4)}"
        self.addCleanup(SmarterAuthToken.objects.filter(name=name).delete)
        with patch(f"{DEPLOYMENT_VIEW_MODULE}.logger") as mock_logger:
            response = self.api_key_action("create", {"name": name, "description": "the chat", "attach": True})
        logged = str(mock_logger.info.call_args_list)
        self.assertIn("created api key", logged)
        self.assertIn(str(self.admin_user.pk), logged)
        self.assertNotIn(self.admin_user.username, logged)
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        api_key = SmarterAuthToken.objects.get(name=name, user=self.admin_user)
        self.assertEqual(api_key.description, "the chat")
        data = ApiKeyActionResponse.model_validate(response.json())
        assert data.new_api_key is not None
        self.assertEqual(data.new_api_key.name, name)
        secret = data.new_api_key.secret
        assert data.page.api_keys is not None
        assert data.page.api_keys.attached is not None
        self.assertEqual(data.page.api_keys.attached.name, name)
        self.assertTrue(LLMClientAPIKey.objects.filter(llmclient=self.resource, api_key=api_key).exists())
        # the secret is the key: it authenticates.
        self.assertTrue(secret.startswith(api_key.token_key))
        self.assertIn("no-cache", response["Cache-Control"])
        # shown once: not on the page.
        response = self.client.get(self.web_url("deployment_by_hashed_id", hashed_id=self.resource.hashed_id))
        self.assertNotIn(secret, response.content.decode())

        # a second key of the same name is refused, and so is an invalid name.
        response = self.api_key_action("create", {"name": name})
        self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST)
        self.assertEqual(response.json()["code"], "duplicate_name")
        response = self.api_key_action("create", {"name": " "})
        self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST)
        self.assertEqual(response.json()["code"], "invalid_name")

    def test_deployment_creates_an_api_key_without_attaching_it(self):
        """Test that the deployment page creates an api key without attaching it, when asked to."""
        self.detach_api_keys()
        name = f"test_deployment_{secrets.token_hex(4)}"
        self.addCleanup(SmarterAuthToken.objects.filter(name=name).delete)
        response = self.api_key_action("create", {"name": name})
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        self.assertIsNone(response.json()["page"]["apiKeys"]["attached"])
        self.assertFalse(LLMClientAPIKey.objects.filter(llmclient=self.resource).exists())

    def test_deployment_api_key_errors(self):
        """Test that the api key actions refuse an invalid request, and an unknown api key."""
        for body in ({}, {"keyId": "not-a-uuid"}):
            with self.subTest(body=body):
                response = self.api_key_action("attach", body)
                self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST)
                self.assertEqual(response.json()["code"], "invalid_request")
        response = self.client.post(
            self.web_url("deployment_api_key_create_by_hashed_id", hashed_id=self.resource.hashed_id),
            data="not json",
            content_type="application/json",
        )
        self.assertEqual(response.json()["code"], "invalid_request")
        response = self.api_key_action("attach", {"keyId": "00000000-0000-0000-0000-000000000000"})
        self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST)
        self.assertEqual(response.json()["code"], "api_key_not_found")
        response = self.api_key_action("detach", hashed_id=LLMClient(id=999999999).hashed_id)
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)
        response = self.client.get(
            self.web_url("deployment_api_key_detach_by_hashed_id", hashed_id=self.resource.hashed_id)
        )
        self.assertEqual(response.status_code, HTTPStatus.METHOD_NOT_ALLOWED)

    def test_deployment_api_keys_of_a_user_who_is_not_an_admin(self):
        """Test that a user who isn't an account admin sees the LLMClient's api key, but can't change it or create one."""
        self.detach_api_keys()
        api_key = self.api_key("admins")
        LLMClientAPIKey.attach(self.resource, api_key)
        self.client.force_login(self.non_admin_user)
        page = self.get_deployment()
        self.assertTrue(page["authenticated"])
        self.assertFalse(page["apiKeys"]["canManage"])
        self.assertFalse(page["apiKeys"]["canCreate"])

        for action, body, code in (
            ("detach", {}, "not_owner"),
            ("attach", {"keyId": str(api_key.key_id)}, "not_owner"),
            ("create", {"name": "not_allowed"}, "not_admin"),
        ):
            with self.subTest(action=action):
                response = self.api_key_action(action, body)
                self.assertEqual(response.status_code, HTTPStatus.FORBIDDEN)
                self.assertEqual(response.json()["code"], code)
        self.assertTrue(LLMClientAPIKey.objects.filter(llmclient=self.resource, api_key=api_key).exists())
        self.assertFalse(SmarterAuthToken.objects.filter(name="not_allowed").exists())

    def test_deployment_api_keys_of_an_account_admin(self):
        """Test that an account admin who isn't staff may create an api key in their account, as staff may."""
        self.detach_api_keys()
        member = self.make_non_admin_an_account_admin()
        self.client.force_login(self.non_admin_user)
        self.assertTrue(self.get_deployment()["apiKeys"]["canCreate"])

        name = f"account_admin_{secrets.token_hex(4)}"
        self.addCleanup(SmarterAuthToken.objects.filter(name=name).delete)
        response = self.api_key_action("create", {"name": name})
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        api_key = SmarterAuthToken.objects.get(name=name)
        self.assertEqual(api_key.user, self.non_admin_user)
        self.assertEqual(api_key.user_profile, member)

    def test_deployment_api_key_of_another_account(self):
        """Test that a staff user without a profile in the LLMClient's account can't create its api keys."""
        request = RequestFactory().post("/")
        request.user = MagicMock(is_staff=True)
        with patch(f"{DEPLOYMENT_VIEW_MODULE}.UserProfile.objects.filter") as user_profiles:
            user_profiles.return_value.first.return_value = None
            with self.assertRaises(DeploymentApiError) as raised:
                LLMClientDeploymentApiKeyCreateView().handle(
                    request, self.resource, CreateApiKeyRequest(name="elsewhere")
                )
        self.assertEqual(raised.exception.code, "not_account_admin")
        self.assertEqual(raised.exception.status, HTTPStatus.FORBIDDEN)

    def test_pages_may_not_be_framed(self):
        """Test that the manifest page and the workbench, the console's pages, may not be framed."""
        for name in ("manifest_by_hashed_id", "chat_by_hashed_id"):
            with self.subTest(page=name):
                response = self.client.get(self.url(name, hashed_id=self.resource.hashed_id))
                self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
                self.assertEqual(response["X-Frame-Options"], "DENY")

    def test_staff_only(self):
        """A staff-only LLMClient has no configuration for anyone but the platform's staff."""
        staff_only = self.throwaway("staff_only")
        LLMClient.objects.filter(pk=staff_only.pk).update(staff_only=True)
        url = self.url("config_by_hashed_id", hashed_id=staff_only.hashed_id)
        self.assertEqual(self.client.post(url).status_code, HTTPStatus.NOT_FOUND)
        profile = platform_staff_profile_factory(self.admin_user)
        self.addCleanup(profile.delete)
        response = self.client.post(url)
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:300])

    def test_private(self):
        """A private LLMClient has no configuration for its owner's colleagues, until it is shared."""
        private = self.throwaway("private")
        LLMClient.objects.filter(pk=private.pk).update(sharing=LLMClient.SharingChoices.PRIVATE)
        url = self.url("config_by_hashed_id", hashed_id=private.hashed_id)
        self.client.force_login(self.non_admin_user)
        self.assertEqual(self.client.post(url).status_code, HTTPStatus.NOT_FOUND)
        LLMClient.objects.filter(pk=private.pk).update(sharing=LLMClient.SharingChoices.SHARED)
        response = self.client.post(url)
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:300])

    def test_workbench_and_config_not_found(self):
        """Test that the resource api, which the console's workbench asks first, and the config api are a 404 for an unknown LLMClient."""
        unknown = LLMClient(id=999999999)
        assert_no_resource(self, unknown.record_locator)
        response = self.client.post(self.url("config_by_hashed_id", hashed_id=unknown.hashed_id))
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)

    def test_config_v1_matches_the_contract(self):
        """Test that Smarter Chat up to 0.7, which lists no contract capability, receives version 1, complete for its owner."""
        response = self.client.post(
            self.url("config_by_hashed_id", hashed_id=self.resource.hashed_id),
            HTTP_X_SMARTER_CLIENT="@smarter.sh/ui-chat",
        )
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        config = PromptChatApiConfigResponseV1.model_validate(response.json())
        self.assertNotIn("contract", response.json()["data"])
        # a workbench url keeps the platform's prompt api url.
        self.assertEqual(config.data.chatbot.url_chatbot, self.resource.url_llmclient)
        # the complete configuration includes e.g. the owner's profile.
        self.assertIn("user_profile", response.json()["data"]["chatbot"])

    def test_config_v2_matches_the_contract(self):
        """Test that a client that asks for version 2 of the contract receives it, without legacy keys."""
        response = self.client.post(
            self.url("config_by_hashed_id", hashed_id=self.resource.hashed_id),
            HTTP_X_SMARTER_CAPABILITIES=CHAT_CONTRACT_V2_CAPABILITY,
        )
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        config = PromptChatApiConfigResponse.model_validate(response.json())
        self.assertEqual(config.data.contract, 2)
        self.assertEqual(config.data.llmclient.url_llmclient, self.resource.url_llmclient)
        content = response.content.decode()
        self.assertNotIn('"chatbot', content)
        self.assertNotIn("url_chatbot", content)

    def test_config_is_lean_by_default(self):
        """Test that the complete configuration leaves out its diagnostic parts unless the client asks for them."""
        response = self.client.post(self.url("config_by_hashed_id", hashed_id=self.resource.hashed_id))
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        data = PromptChatApiConfigResponse.model_validate(response.json()).data
        payload = response.json()["data"]
        self.assertEqual(
            set(payload["history"]), {"approval", "chat_history", "content_choices", "feedback", "interview"}
        )
        self.assertLessEqual(set(payload["meta_data"]), set(PUBLIC_META_DATA_FIELDS))
        self.assertIn("is_authentication_required", payload["meta_data"])
        self.assertEqual(data.plugins.plugins, [])
        self.assertEqual(data.plugins.meta_data.plugins_returned, 0)
        self.assertIsInstance(data.plugins.meta_data.total_plugins, int)
        self.assertEqual(data.extensions.extensions if data.extensions else [], [])
        # the complete LLMClient, e.g. its owner's profile, isn't diagnostic.
        self.assertIn("user_profile", payload["llmclient"])

    def test_config_verbose(self):
        """Test that ?verbose=true adds the tool calls, the complete meta data, and the plugin and extension lists."""
        url = self.url("config_by_hashed_id", hashed_id=self.resource.hashed_id)
        for value in ("true", "1", "True"):
            with self.subTest(value=value):
                response = self.client.post(f"{url}?{VERBOSE_PARAMETER}={value}")
                self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
                data = PromptChatApiConfigResponse.model_validate(response.json()).data
                payload = response.json()["data"]
                self.assertEqual(
                    set(payload["history"]),
                    {
                        "approval",
                        "chat_history",
                        "content_choices",
                        "feedback",
                        "interview",
                        "prompt_tool_call_history",
                    },
                )
                self.assertIn("llmclient", payload["meta_data"])
                self.assertIn("plugins", payload["plugins"])
                self.assertEqual(
                    data.plugins.meta_data.plugins_returned, min(data.plugins.meta_data.total_plugins or 0, 10)
                )
        response = self.client.post(f"{url}?{VERBOSE_PARAMETER}=false")
        self.assertEqual(
            set(response.json()["data"]["history"]),
            {"approval", "chat_history", "content_choices", "feedback", "interview"},
        )

    def test_config_tags_its_logs_with_the_session_key(self):
        """Test that the config api tags the rest of its request's logs with the chat's session key, e.g. a new one."""
        module = "smarter.apps.backoffice.prompt.views.detailviews.prompt_config_view"
        url = self.url("config_by_hashed_id", hashed_id=self.resource.hashed_id)
        with (
            patch(f"{module}.waffle.switch_is_active", return_value=True),
            patch(f"{module}.session_key_context") as session_key_context,
        ):
            response = self.client.post(url, HTTP_X_SMARTER_CAPABILITIES=CHAT_CONTRACT_V2_CAPABILITY)
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        session_key = PromptChatApiConfigResponse.model_validate(response.json()).data.session_key
        # dispatch() scopes the context to the request, then the session key is set in it.
        scope = call(session_key_context.get.return_value)
        self.assertEqual(session_key_context.set.call_args_list, [scope, call(session_key)])
        session_key_context.reset.assert_called_once_with(session_key_context.set.return_value)

        # while server logs are off, the session key isn't set.
        with (
            patch(f"{module}.waffle.switch_is_active", return_value=False),
            patch(f"{module}.session_key_context") as session_key_context,
        ):
            self.client.post(url)
        self.assertEqual(session_key_context.set.call_args_list, [call(session_key_context.get.return_value)])

    def test_config_restores_the_log_context(self):
        """Test that the config api's session key doesn't outlive its request, even without the log context middleware."""
        module = "smarter.apps.backoffice.prompt.views.detailviews.prompt_config_view"
        request = RequestFactory().post(self.url("config_by_hashed_id", hashed_id=self.resource.hashed_id))
        request.user = self.admin_user
        self.assertIsNone(session_key_context.get())
        with patch(f"{module}.waffle.switch_is_active", return_value=True):
            response = PromptConfigView.as_view()(request, hashed_id=self.resource.hashed_id)
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        self.assertIsNone(session_key_context.get())

    def test_config_v2_is_the_default(self):
        """Test that a client that asks for no version of the contract receives version 2."""
        response = self.client.post(self.url("config_by_hashed_id", hashed_id=self.resource.hashed_id))
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        self.assertEqual(PromptChatApiConfigResponse.model_validate(response.json()).data.contract, 2)

    def test_config_errors_share_one_envelope(self):
        """Test that a config api error is the contract's error envelope, without a stack trace."""
        unknown = LLMClient(id=999999999)
        response = self.client.post(self.url("config_by_hashed_id", hashed_id=unknown.hashed_id))
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)
        error = PromptChatApiErrorResponse.model_validate(response.json()).error
        self.assertEqual(error.errorClass, "PromptChatApiNotFoundError")
        self.assertEqual(error.description, "LLMClient not found.")
        self.assertNotIn("stacktrace", response.json()["error"])

    def test_config_not_found_is_not_an_error_log(self):
        """Test that a request for a deleted or unknown LLMClient's config, the client's error, writes no ERROR log."""
        module = "smarter.apps.backoffice.prompt.views.detailviews.prompt_config_view"
        unknown = LLMClient(id=999999999)
        url = self.url("config_by_hashed_id", hashed_id=unknown.hashed_id)
        with self.assertNoLogs(module, level="ERROR"):
            response = self.client.post(url)
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)

    def test_config_get_when_not_allowed_is_not_a_warning(self):
        """Test that a GET while the ALLOW_API_GET switch is inactive is a 405, and the view logs no WARNING or ERROR: Django's own WARNING records the 405 (#1275)."""
        module = "smarter.apps.backoffice.prompt.views.detailviews.prompt_config_view"
        url = self.url("config_by_hashed_id", hashed_id=self.resource.hashed_id)
        with (
            patch(f"{module}.waffle.switch_is_active", return_value=False),
            self.assertNoLogs(module, level="WARNING"),
            self.assertLogs("django.request", level="WARNING") as django_logs,
        ):
            response = self.client.get(url)
        self.assertEqual(response.status_code, HTTPStatus.METHOD_NOT_ALLOWED)
        self.assertIn("Method Not Allowed", "\n".join(django_logs.output))

    def test_config_is_csrf_exempt(self):
        """Test that the config api, which only reads, accepts a POST without a CSRF token."""
        self.assertTrue(getattr(PromptConfigView.as_view(), "csrf_exempt", False))

    def test_config_get_when_allowed(self):
        """Test that the config api answers a GET when the ALLOW_API_GET switch is active."""
        url = self.url("config_by_hashed_id", hashed_id=self.resource.hashed_id)
        with patch(
            "smarter.apps.backoffice.prompt.views.detailviews.prompt_config_view.waffle.switch_is_active",
            return_value=True,
        ):
            response = self.client.get(url)
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])


class TestPromptSessionAndConfigView(TestAccountMixin):
    """Test SmarterPromptSession, and the PromptConfigView members that the config api doesn't reach."""

    def setUp(self):
        super().setUp()
        self.llmclient = LLMClient.objects.create(
            name=f"test_prompt_session_{self.hash_suffix}", user_profile=self.user_profile
        )
        self.addCleanup(LLMClient.objects.filter(pk=self.llmclient.pk).delete)
        self.request = RequestFactory().get("/workbench/")
        self.request.user = self.admin_user

    def test_prompt_session(self):
        """Test that a session is established for a session key and LLMClient, and identified by its key."""
        session_key = secrets.token_hex(32)
        self.addCleanup(Prompt.objects.filter(session_key=session_key).delete)
        session = SmarterPromptSession(self.request, session_key, llmclient=self.llmclient)
        self.assertEqual(session.session_key, session_key)
        self.assertEqual(session.llmclient, self.llmclient)
        self.assertIsNotNone(session.chat_helper)
        self.assertIs(session.prompt, session.chat_helper.prompt)
        self.assertIn(session_key, str(session))
        # the log's formatter masks the key in a session that is logged.
        self.assertNotIn(session_key, mask_session_keys(str(session)))
        self.assertEqual(repr(session), str(session))
        self.assertTrue(str(session).startswith(f"SmarterPromptSession[{id(session)}]"))
        self.assertEqual(session, session)
        self.assertNotEqual(session, session_key)
        self.assertIs(session.__eq__(session_key), NotImplemented)
        self.assertEqual(hash(session), hash(session_key))
        self.assertEqual(len({session, session}), 1)
        self.assertIn("SmarterPromptSession", session.formatted_class_name)
        self.assertEqual(
            session.clean_url("https://example.com/workbench/config/?a=1"), "https://example.com/workbench"
        )
        self.assertEqual(SmarterChatappViewError("x").get_formatted_err_message, "Smarter Chatapp error")

    def test_config_view_members(self):
        """Test the config view's url cleaning, llmclient_helper setter, and config() without a session."""
        view = PromptConfigView()
        self.assertEqual(view.clean_url("https://example.com/workbench/config/?a=1"), "https://example.com/workbench")
        self.assertEqual(view.clean_url("https://example.com/workbench/"), "https://example.com/workbench/")

        view.llmclient_helper = None  # type: ignore[assignment]
        self.assertIsNone(view.llmclient)

        # the helper's identity is None, because a view's user profile, once set, is immutable.
        helper = MagicMock(llmclient=self.llmclient, account=None, user=None, user_profile=None)
        view.llmclient_helper = helper
        self.assertEqual(view.llmclient, self.llmclient)
        self.assertEqual(str(view), str(self.llmclient))

        view.session = None
        self.assertEqual(view.config(), {})

    def test_an_invalid_configuration_is_logged_without_its_values(self):
        """Test that the log names the invalid fields of a configuration, and doesn't quote their values."""
        text = "a private message"
        with self.assertRaises(ValidationError) as raised:
            PromptChatApiConfigResponse.model_validate({"data": text})
        self.assertIn(text, str(raised.exception))
        view = PromptConfigView()
        with (
            patch.object(view, "config", side_effect=raised.exception),
            patch.object(view, "error_response") as error_response,
            patch(f"{PromptConfigView.__module__}.logger") as mock_logger,
        ):
            response = view.config_response(self.request)
        self.assertIs(response, error_response.return_value)
        logged = str(mock_logger.error.call_args)
        self.assertIn("data", logged)
        self.assertNotIn(text, logged)


class TestPromptConfigViewForDeployedHosts(TestAccountMixin):
    """Test the config api as a deployed LLMClient's own host serves it, to pages that embed Smarter Chat."""

    def setUp(self):
        super().setUp()
        self.llmclient = LLMClient.objects.create(
            name=f"test_public_config_{self.hash_suffix}", user_profile=self.user_profile
        )
        self.addCleanup(LLMClient.objects.filter(pk=self.llmclient.pk).delete)
        # update(), rather than save(), whose signals would deploy it.
        LLMClient.objects.filter(pk=self.llmclient.pk).update(deployed=True)
        self.llmclient.refresh_from_db()
        self.signing_secret = ""
        self.host = f"public-config-{self.hash_suffix}.{self.account.account_number}.api.example.com"

    def post(self, user=None, data=None, **headers):
        """POST /config/ to the LLMClient's host, anonymously by default."""
        request = RequestFactory().post(
            "/config/", data=data or {}, content_type="application/json", HTTP_HOST=self.host, **headers
        )
        request.user = user or AnonymousUser()
        with (
            override_settings(ALLOWED_HOSTS=["*"]),
            patch(
                "smarter.apps.backoffice.prompt.views.detailviews.prompt_config_view.get_cached_llmclient_by_request",
                return_value=self.llmclient,
            ),
        ):
            response = PromptConfigView.as_view()(request)
        assert isinstance(response, HttpResponse)
        self.addCleanup(Prompt.objects.filter(llmclient=self.llmclient).delete)
        return response

    def test_public_config_for_an_anonymous_client(self):
        """Test that a deployed LLMClient without api keys serves its public configuration to anyone."""
        response = self.post()
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        payload = json.loads(response.content)
        PromptChatApiConfigResponse.model_validate(payload)
        data = payload["data"]
        self.assertEqual(data["contract"], 2)
        self.assertNotIn("user_profile", data["llmclient"])
        self.assertEqual(set(data["history"]), {"approval", "chat_history", "content_choices", "feedback", "interview"})
        self.assertEqual(data["plugins"]["plugins"], [])
        self.assertIsInstance(data["llmclient"]["total_tools"], int)
        content = response.content.decode()
        self.assertNotIn(self.admin_user.email, content)
        self.assertNotIn(self.admin_user.username, content)

    def test_public_config_ignores_verbose(self):
        """Test that a deployed LLMClient's own host returns its public configuration, even with ?verbose=true."""
        request = RequestFactory().post(
            f"/config/?{VERBOSE_PARAMETER}=true", data={}, content_type="application/json", HTTP_HOST=self.host
        )
        request.user = self.admin_user
        with (
            override_settings(ALLOWED_HOSTS=["*"]),
            patch(
                "smarter.apps.backoffice.prompt.views.detailviews.prompt_config_view.get_cached_llmclient_by_request",
                return_value=self.llmclient,
            ),
            patch.object(LLMClientHelper, "to_json") as to_json,
        ):
            response = PromptConfigView.as_view()(request)
        self.addCleanup(Prompt.objects.filter(llmclient=self.llmclient).delete)
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        data = json.loads(response.content)["data"]
        self.assertEqual(set(data["history"]), {"approval", "chat_history", "content_choices", "feedback", "interview"})
        self.assertLessEqual(set(data["meta_data"]), set(PUBLIC_META_DATA_FIELDS))
        # the complete meta data is never built for the public configuration.
        to_json.assert_not_called()

    def test_public_config_for_an_authenticated_client(self):
        """Test that an api key's user, too, receives only the public configuration from the host."""
        data = json.loads(self.post(user=self.non_admin_user).content)["data"]
        self.assertNotIn("user_profile", data["llmclient"])

    def test_public_config_v1(self):
        response = self.post(HTTP_X_SMARTER_CLIENT="@smarter.sh/ui-chat")
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        PromptChatApiConfigResponseV1.model_validate(json.loads(response.content))
        data = json.loads(response.content)["data"]
        self.assertNotIn("user_profile", data["chatbot"])

    def test_malformed_session_key_cookie_starts_a_new_session(self):
        """
        Test that a malformed session_key cookie is ignored, not a server error.

        The browser sends
        cookies of the platform's domain, e.g. the web console's, to every deployed LLMClient's host.
        """
        response = self.post(HTTP_COOKIE="session_key=not-a-session-key")
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        session_key = json.loads(response.content)["data"]["session_key"]
        self.assertRegex(session_key, r"^[0-9a-f]{64}$")
        self.assertTrue(Prompt.objects.filter(session_key=session_key, llmclient=self.llmclient).exists())

    def test_session_key_of_another_llmclient_starts_a_new_session(self):
        """Test that a key of another LLMClient's session starts a new session, rather than continuing that chat."""
        other = LLMClient.objects.create(name=f"test_other_config_{self.hash_suffix}", user_profile=self.user_profile)
        self.addCleanup(LLMClient.objects.filter(pk=other.pk).delete)
        other_key = secrets.token_hex(32)
        other_prompt = Prompt.objects.create(
            session_key=other_key, llmclient=other, user_profile=self.user_profile, ip_address="127.0.0.1"
        )
        self.addCleanup(Prompt.objects.filter(pk=other_prompt.pk).delete)

        response = self.post(HTTP_COOKIE=f"session_key={other_key}")
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        session_key = json.loads(response.content)["data"]["session_key"]
        self.assertNotEqual(session_key, other_key)
        self.assertEqual(Prompt.objects.get(session_key=session_key).llmclient, self.llmclient)
        # the other LLMClient's session is left as it was.
        other_prompt.refresh_from_db()
        self.assertEqual(other_prompt.llmclient, other)

    def test_session_key_of_the_same_llmclient_continues_its_session(self):
        """Test that the LLMClient's own session key continues its session."""
        first = json.loads(self.post().content)["data"]["session_key"]
        second = json.loads(self.post(HTTP_COOKIE=f"session_key={first}").content)["data"]["session_key"]
        self.assertEqual(second, first)

    def config_as(self, user_id: str = "", session_key: str = "", new_session: bool = False) -> HttpResponse:
        """POST /config/ as a user of the application that embeds the chat, or anonymously."""
        headers = {}
        if session_key:
            headers["HTTP_COOKIE"] = f"session_key={session_key}"
        if user_id:
            claims = {"sub": user_id, "exp": int(time.time()) + 300}
            headers["HTTP_X_SMARTER_USER_TOKEN"] = jwt.encode(claims, self.signing_secret, algorithm="HS256")
        return self.post(data={"new_session": new_session}, **headers)

    def session_of(self, *args, **kwargs) -> str:
        """The session key that config_as() returns."""
        response = self.config_as(*args, **kwargs)
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        return json.loads(response.content)["data"]["session_key"]

    def recognize_users(self, mode: str):
        """Set the LLMClient's authentication mode, with a Secret that signs its users' tokens."""
        self.signing_secret = secrets.token_hex(32)
        secret = secret_factory(
            user_profile=self.user_profile,
            name=f"test_config_secret_{self.hash_suffix}",
            description="For unit testing.",
            value=self.signing_secret,
        )
        self.addCleanup(Secret.objects.filter(pk=secret.pk).delete)
        LLMClient.objects.filter(pk=self.llmclient.pk).update(authentication_mode=mode, authentication_secret=secret)
        self.llmclient.refresh_from_db()

    def test_a_user_continues_their_session_on_another_device(self):
        """Test that a user without a session key, as on a new device, gets their latest session."""
        self.recognize_users("optional")
        session = self.session_of("ada")
        self.assertEqual(self.session_of("ada"), session)
        self.assertEqual(self.session_of("ada", session_key=session), session)
        # the New chat button's session is the latest one from then on.
        new_session = self.session_of("ada", session_key=session, new_session=True)
        self.assertNotEqual(new_session, session)
        self.assertEqual(self.session_of("ada"), new_session)

    def test_sessions_belong_to_their_users(self):
        """Test that a session key opens its session only for the user who started it."""
        self.recognize_users("optional")
        anonymous = self.session_of()
        ada = self.session_of("ada")
        bob = self.session_of("bob")
        self.assertEqual(len({anonymous, ada, bob}), 3)
        # signing in, signing out, and switching users never open the session that came before.
        self.assertEqual(self.session_of("ada", session_key=anonymous), ada)
        self.assertEqual(self.session_of("bob", session_key=ada), bob)
        self.assertNotIn(self.session_of(session_key=ada), {anonymous, ada, bob})
        # an anonymous session continues with its key, and never without it.
        self.assertEqual(self.session_of(session_key=anonymous), anonymous)
        self.assertNotEqual(self.session_of(), anonymous)

    def test_the_users_id_is_not_stored(self):
        self.recognize_users("optional")
        prompt = Prompt.objects.get(session_key=self.session_of("ada"))
        self.assertEqual(prompt.end_user, end_user_key(self.llmclient.pk, "ada"))
        self.assertEqual(Prompt.objects.get(session_key=self.session_of()).end_user, "")

    def test_a_required_user(self):
        self.recognize_users("required")
        response = self.config_as()
        self.assertEqual(response.status_code, HTTPStatus.UNAUTHORIZED, response.content[:500])
        error = PromptChatApiErrorResponse.model_validate(json.loads(response.content)).error
        self.assertEqual(error.errorClass, "PromptChatApiUnauthorizedError")
        self.assertFalse(Prompt.objects.filter(llmclient=self.llmclient).exists())
        self.session_of("ada")

    def test_prompt_url_is_on_the_same_host(self):
        """Test that the configuration sends the page's prompts to the host that served it."""
        data = json.loads(self.post().content)["data"]
        url = urlparse(data["llmclient"]["url_llmclient"])
        self.assertEqual(url.netloc, self.host)
        self.assertEqual(url.path, "/prompt/")

    def test_undeployed_llmclient_is_not_found(self):
        LLMClient.objects.filter(pk=self.llmclient.pk).update(deployed=False)
        self.llmclient.refresh_from_db()
        response = self.post()
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND, response.content[:500])
        error = PromptChatApiErrorResponse.model_validate(json.loads(response.content)).error
        self.assertEqual(error.errorClass, "PromptChatApiNotFoundError")

    def test_llmclient_with_an_api_key_requires_authentication(self):
        """An LLMClient with an API key refuses anonymous clients and other users, and accepts its owner's login."""
        api_key, _ = SmarterAuthToken.objects.create(
            user_profile=self.user_profile,
            user=self.admin_user,
            name=f"test_public_config_{self.hash_suffix}",
            description="test",
        )  # type: ignore[misc]
        self.addCleanup(SmarterAuthToken.objects.filter(pk=api_key.pk).delete)
        LLMClientAPIKey.attach(self.llmclient, api_key)
        for user in (None, self.non_admin_user):
            response = self.post(user=user)
            self.assertEqual(response.status_code, HTTPStatus.FORBIDDEN, response.content[:500])
            error = PromptChatApiErrorResponse.model_validate(json.loads(response.content)).error
            self.assertEqual(error.errorClass, "PromptChatApiForbiddenError")
        self.assertEqual(self.post(user=self.admin_user).status_code, HTTPStatus.OK)

    def test_anonymous_client_of_a_workbench_url_is_not_found(self):
        """Test that a url with an id, which requires a user who may read the LLMClient, is a 404 to anonymous clients."""
        request = RequestFactory().post(f"/workbench/llm-clients/{self.llmclient.hashed_id}/config/")
        request.user = AnonymousUser()
        response = PromptConfigView.as_view()(request, hashed_id=self.llmclient.hashed_id)
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)

    def test_unresolved_host_is_not_found(self):
        """Test that a host that resolves to no LLMClient is the contract's 404, not a server error."""
        request = RequestFactory().post("/config/", data={}, content_type="application/json", HTTP_HOST=self.host)
        request.user = AnonymousUser()
        with (
            override_settings(ALLOWED_HOSTS=["*"]),
            patch(
                "smarter.apps.backoffice.prompt.views.detailviews.prompt_config_view.get_cached_llmclient_by_request",
                return_value=None,
            ),
            patch("smarter.apps.backoffice.prompt.views.detailviews.prompt_config_view.LLMClientHelper") as helper,
        ):
            helper.return_value.llmclient = None
            response = PromptConfigView.as_view()(request)
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND, response.content[:300])
