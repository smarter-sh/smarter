"""
Test which credentials an LLMClient with an API key accepts, on each api that Smarter Chat calls.

See :meth:`smarter.apps.frontoffice.llmclient.models.LLMClientAPIKey.accepts_request`.
"""

from http import HTTPStatus

from django.urls import reverse
from rest_framework.test import APIClient

from smarter.apps.backoffice.api.v1.tests.base_class import ApiV1TestBase
from smarter.apps.backoffice.prompt.contract.const import API_KEY_REQUIRED_MESSAGE
from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.apps.frontoffice.llmclient.api.v1.urls import (
    LLMClientApiV1ReverseViews as Names,
)
from smarter.apps.frontoffice.llmclient.models import LLMClient, LLMClientAPIKey
from smarter.apps.frontoffice.llmclient.tests.base_classes import (
    TestLLMClientQueuedTasksMixin,
)

VIEWS = (
    Names.default_llmclient_api_view_by_hashed_id,
    Names.chat_config_view_by_hashed_id,
    Names.feedback_view_by_hashed_id,
    Names.transcription_view_by_hashed_id,
    Names.attachment_view_by_hashed_id,
)
"""The names of the urls that Smarter Chat calls."""


class TestLLMClientApiKeyAccess(ApiV1TestBase, TestLLMClientQueuedTasksMixin):
    """Test that only the attached API key, and the owner's own login, give access to an LLMClient that has one."""

    def setUp(self):
        super().setUp()
        self.llmclient = LLMClient.objects.create(
            name=f"test_api_key_access_{self.hash_suffix}", user_profile=self.non_admin_user_profile
        )
        self.addCleanup(LLMClient.objects.filter(pk=self.llmclient.pk).delete)
        self.addCleanup(Prompt.objects.filter(llmclient=self.llmclient).delete)
        # update(), rather than save(), whose signals would deploy it.
        LLMClient.objects.filter(pk=self.llmclient.pk).update(deployed=True)
        self.attached_token, self.attached_key = self.api_key("attached")
        _, self.other_key = self.api_key("other")
        LLMClientAPIKey.attach(self.llmclient, self.attached_token)

    def api_key(self, name: str) -> tuple[SmarterAuthToken, str]:
        """Create an API key of the LLMClient's owner."""
        token, key = SmarterAuthToken.objects.create(  # type: ignore[misc]
            user_profile=self.non_admin_user_profile,
            name=f"test_{name}_{self.hash_suffix}",
            user=self.non_admin_user,
            description="test",
        )
        self.addCleanup(SmarterAuthToken.objects.filter(pk=token.pk).delete)
        return token, key

    def post(self, name: str, key: str = "", user=None):
        """Post an empty body to one of the LLMClient's urls, with an API key, a session, or neither."""
        client = APIClient()
        if user is not None:
            client.force_login(user)
        headers = {"Authorization": f"Token {key}"} if key else {}
        url = reverse(f"{Names.namespace}:{name}", kwargs={"hashed_id": self.llmclient.hashed_id})
        return client.post(url, data={}, format="json", headers=headers)

    def is_refused(self, response) -> bool:
        """Return whether a response is the refusal of the request's credentials."""
        return response.status_code == HTTPStatus.FORBIDDEN and API_KEY_REQUIRED_MESSAGE in response.content.decode()

    def test_the_attached_key(self):
        for name in VIEWS:
            with self.subTest(view=name):
                response = self.post(name, key=self.attached_key)
                self.assertNotEqual(response.status_code, HTTPStatus.FORBIDDEN, response.content[:300])
        response = self.post(Names.chat_config_view_by_hashed_id, key=self.attached_key)
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:300])

    def test_another_key_of_the_owner(self):
        for name in VIEWS:
            with self.subTest(view=name):
                response = self.post(name, key=self.other_key)
                self.assertTrue(self.is_refused(response), response.content[:300])

    def test_an_anonymous_request(self):
        for name in VIEWS:
            with self.subTest(view=name):
                response = self.post(name)
                self.assertIn(response.status_code, (HTTPStatus.FORBIDDEN, HTTPStatus.NOT_FOUND))

    def test_the_owners_login(self):
        for name in VIEWS:
            with self.subTest(view=name):
                response = self.post(name, user=self.non_admin_user)
                self.assertNotEqual(response.status_code, HTTPStatus.FORBIDDEN, response.content[:300])

    def test_another_users_login(self):
        """Even a superuser, who may read the LLMClient, may not prompt it."""
        for name in VIEWS:
            with self.subTest(view=name):
                response = self.post(name, user=self.admin_user)
                self.assertTrue(self.is_refused(response), response.content[:300])

    def test_a_refused_request_opens_no_session(self):
        self.post(Names.chat_config_view_by_hashed_id, key=self.other_key)
        self.assertFalse(Prompt.objects.filter(llmclient=self.llmclient).exists())

    def test_an_inactive_key_protects_nothing(self):
        SmarterAuthToken.objects.filter(pk=self.attached_token.pk).update(is_active=False)
        response = self.post(Names.chat_config_view_by_hashed_id, key=self.other_key)
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:300])
