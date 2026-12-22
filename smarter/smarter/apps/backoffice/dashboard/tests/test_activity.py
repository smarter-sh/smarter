"""Test the dashboard's "Recent Activity" api view, :mod:`smarter.apps.backoffice.dashboard.views.views.api.activity`."""

from http import HTTPStatus
from typing import Optional
from unittest.mock import patch

from django.test import Client
from django.urls import reverse

from smarter.apps.backoffice.dashboard.views.views.api.activity import (
    PAGE_SIZE,
    activity_scope,
    journal_total_tokens,
)
from smarter.apps.backoffice.dashboard.views.views.api.urls import (
    DashboardApiReverseNames,
)
from smarter.apps.backoffice.prompt.contract.models import (
    PromptChatApiCompletion,
    PromptChatApiUsage,
)
from smarter.apps.backoffice.proxy.services import Usage
from smarter.apps.core.account.models import Account, User, UserProfile
from smarter.apps.core.account.tests.factories import (
    factory_account_teardown,
    mortal_user_factory,
)
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.journal.messages import MAX_MESSAGE_LENGTH, journal_message
from smarter.apps.core.journal.models import SAMJournal
from smarter.lib import json
from smarter.lib.typing import SmarterDictType


def prompt_response(total_tokens: int) -> SmarterDictType:
    """A journaled LLMClient prompt's response, whose completion reports its usage."""
    usage = PromptChatApiUsage(prompt_tokens=total_tokens - 1, completion_tokens=1, total_tokens=total_tokens)
    completion = PromptChatApiCompletion(model="test-model", usage=usage)
    return {"data": {"completion": completion.model_dump(mode="json")}}


def passthrough_response(total_tokens: int) -> SmarterDictType:
    """A journaled Proxy passthrough's response, with the usage that the proxy journals."""
    usage = Usage(prompt_tokens=total_tokens - 1, completion_tokens=1, total_tokens=total_tokens, model="test-model")
    return {"status": 200, "usage": usage.as_dict()}


class TestActivityApiView(TestAccountMixin):
    """Test ActivityView, which lists a page of the journaled activity that the user may see."""

    other_user: User
    other_account: Account
    other_user_profile: UserProfile

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # a user of another account, whose activity only a superuser sees.
        cls.other_user, cls.other_account, cls.other_user_profile = mortal_user_factory()

    @classmethod
    def tearDownClass(cls):
        try:
            factory_account_teardown(cls.other_user, cls.other_account, cls.other_user_profile)
        finally:
            super().tearDownClass()

    def setUp(self):
        super().setUp()
        self.client = Client()
        self.addCleanup(self.client.logout)
        self.client.force_login(self.admin_user)
        self.url = reverse(f"{DashboardApiReverseNames.namespace}:{DashboardApiReverseNames.activity}")

    def journal(
        self,
        user,
        command: str,
        status_code: int = HTTPStatus.OK,
        response: Optional[SmarterDictType] = None,
        thing: str = "Plugin",
    ) -> SAMJournal:
        if response is None:
            response = {"message": f"Plugin test {command} successfully"}
        entry = SAMJournal.objects.create_entry(
            user=user,
            thing=thing,
            command=command,
            request={},
            response=response,
            status_code=status_code,
        )
        self.addCleanup(entry.delete)
        return entry

    def activity(self, page: Optional[int] = None) -> SmarterDictType:
        body = {} if page is None else {"page": page}
        response = self.client.post(self.url, data=json.dumps(body), content_type="application/json")
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:300])
        return json.loads(response.content)

    def usernames(self, data: SmarterDictType) -> set:
        return {item["user"] for item in data["items"]}

    def be_staff(self, user: User) -> None:
        """Make the user staff, for this test only."""
        user.is_staff = True
        user.save(update_fields=["is_staff"])

        def restore():
            user.is_staff = False
            user.save(update_fields=["is_staff"])

        self.addCleanup(restore)

    def test_journal_message(self):
        self.assertEqual(journal_message({"message": "applied"}), "applied")
        self.assertEqual(journal_message({"error": {"description": "invalid manifest"}}), "invalid manifest")
        self.assertEqual(journal_message({"message": "x" * 1000}), "x" * MAX_MESSAGE_LENGTH)
        self.assertIsNone(journal_message({"data": {}}))
        self.assertIsNone(journal_message(["not", "a", "dict"]))

    def test_journal_total_tokens(self):
        self.assertEqual(journal_total_tokens("prompt", prompt_response(1053)), 1053)
        self.assertEqual(journal_total_tokens("passthrough", passthrough_response(1714)), 1714)
        self.assertIsNone(journal_total_tokens("apply", prompt_response(10)))
        self.assertIsNone(journal_total_tokens("prompt", ["not", "a", "dict"]))
        self.assertIsNone(journal_total_tokens("prompt", {"data": {}}))
        self.assertIsNone(journal_total_tokens("prompt", {"data": {"completion": {"choices": "invalid"}}}))
        self.assertIsNone(journal_total_tokens("prompt", {"data": {"completion": {"model": "no usage"}}}))
        self.assertIsNone(journal_total_tokens("passthrough", {"usage": None}))
        self.assertIsNone(journal_total_tokens("passthrough", {"usage": {"totalTokens": "many"}}))

    def test_activity_scope(self):
        self.assertEqual(activity_scope(self.admin_user), "all")
        self.assertEqual(activity_scope(self.non_admin_user), "own")
        self.be_staff(self.non_admin_user)
        self.assertEqual(activity_scope(self.non_admin_user), "account")

    def test_activity(self):
        """The commands that change something, and the prompts with their tokens, are listed newest first."""
        self.journal(self.admin_user, "apply")
        self.journal(self.admin_user, "get")
        self.journal(
            self.admin_user,
            "delete",
            status_code=HTTPStatus.NOT_FOUND,
            response={"error": {"description": "Plugin test not found"}},
        )
        self.journal(self.admin_user, "prompt", response=prompt_response(1053), thing="LLMClient")
        self.journal(self.admin_user, "passthrough", response=passthrough_response(1714), thing="Proxy")
        data = self.activity()
        self.assertIsInstance(data["journal_enabled"], bool)
        self.assertEqual(data["scope"], "all")
        rows = [(item["command"], item["status_code"], item["message"], item["total_tokens"]) for item in data["items"]]
        self.assertEqual(
            rows[:4],
            [
                ("passthrough", 200, None, 1714),
                ("prompt", 200, None, 1053),
                ("delete", 404, "Plugin test not found", None),
                ("apply", 200, "Plugin test apply successfully", None),
            ],
        )
        self.assertNotIn("get", [item["command"] for item in data["items"]])
        newest = data["items"][0]
        self.assertEqual(newest["user"], self.admin_user.username)
        self.assertEqual(newest["thing"], "Proxy")
        self.assertIsNotNone(newest["created_at"])

    def test_superuser_sees_everyone(self):
        self.journal(self.other_user, "deploy")
        self.journal(self.non_admin_user, "undeploy")
        self.assertTrue({self.other_user.username, self.non_admin_user.username} <= self.usernames(self.activity()))

    def test_staff_sees_their_account(self):
        self.be_staff(self.non_admin_user)
        self.client.force_login(self.non_admin_user)
        self.journal(self.other_user, "deploy")
        self.journal(self.admin_user, "apply")
        self.journal(self.non_admin_user, "undeploy")
        data = self.activity()
        self.assertEqual(data["scope"], "account")
        self.assertEqual(self.usernames(data), {self.admin_user.username, self.non_admin_user.username})

    def test_user_sees_their_own(self):
        self.client.force_login(self.non_admin_user)
        self.journal(self.other_user, "deploy")
        self.journal(self.admin_user, "apply")
        self.journal(self.non_admin_user, "undeploy")
        data = self.activity()
        self.assertEqual(data["scope"], "own")
        self.assertEqual(self.usernames(data), {self.non_admin_user.username})

    def test_activity_is_paginated(self):
        self.client.force_login(self.non_admin_user)
        oldest = self.journal(self.non_admin_user, "delete")
        for _ in range(PAGE_SIZE + 1):
            self.journal(self.non_admin_user, "apply")
        first = self.activity()
        self.assertEqual(len(first["items"]), PAGE_SIZE)
        self.assertEqual(first["pagination"]["page"], 1)
        self.assertEqual(first["pagination"]["pageSize"], PAGE_SIZE)
        self.assertEqual(first["pagination"]["count"], PAGE_SIZE + 2)
        self.assertEqual(first["pagination"]["numPages"], 2)
        second = self.activity(page=2)
        self.assertEqual(second["pagination"]["page"], 2)
        self.assertEqual(len(second["items"]), 2)
        self.assertEqual(second["items"][-1]["command"], oldest.command)

    def test_activity_ignores_an_invalid_body(self):
        self.client.force_login(self.non_admin_user)
        self.journal(self.non_admin_user, "apply")
        for body in ("not json", "[1, 2]", json.dumps({"page": "x"})):
            response = self.client.post(self.url, data=body, content_type="application/json")
            self.assertEqual(response.status_code, HTTPStatus.OK, body)
            self.assertEqual(json.loads(response.content)["pagination"]["page"], 1, body)

    def detail(self, key: str):
        url = reverse(
            f"{DashboardApiReverseNames.namespace}:{DashboardApiReverseNames.activity_detail}", kwargs={"key": key}
        )
        return self.client.post(url)

    def test_detail_of_an_entry(self):
        """An entry of the activity opens with its request and response, and its key is in the activity's items."""
        self.client.force_login(self.non_admin_user)
        entry = self.journal(self.non_admin_user, "prompt", response=prompt_response(42), thing="LLMClient")
        self.assertEqual(self.activity()["items"][0]["key"], entry.key)
        with patch("smarter.apps.backoffice.dashboard.views.views.api.activity.journal_entry_accessed") as accessed:
            response = self.detail(entry.key)
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:300])
        detail = json.loads(response.content)
        self.assertEqual(detail["key"], entry.key)
        self.assertEqual(detail["user"], self.non_admin_user.username)
        self.assertEqual(detail["command"], "prompt")
        self.assertEqual(detail["statusCode"], 200)
        self.assertEqual(detail["request"], {})
        self.assertEqual(detail["response"], prompt_response(42))
        accessed.send.assert_called_once()

    def test_detail_is_only_of_the_activity_that_the_user_may_see(self):
        others = self.journal(self.admin_user, "apply")
        unlisted = self.journal(self.non_admin_user, "get")
        self.client.force_login(self.non_admin_user)
        self.assertEqual(self.detail(others.key).status_code, HTTPStatus.NOT_FOUND)
        self.assertEqual(self.detail(unlisted.key).status_code, HTTPStatus.NOT_FOUND)
        self.assertEqual(self.detail("no-such-key").status_code, HTTPStatus.NOT_FOUND)
        self.be_staff(self.non_admin_user)
        self.assertEqual(self.detail(others.key).status_code, HTTPStatus.OK)

    def test_activity_anonymous(self):
        self.client.logout()
        response = self.client.post(self.url)
        self.assertEqual(response.status_code, HTTPStatus.FOUND)
