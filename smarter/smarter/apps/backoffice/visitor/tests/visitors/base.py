"""The LLMClient, chat sessions and requests that the visitors' tests share."""

import secrets
from typing import Optional

from django.http import HttpRequest
from django.test import RequestFactory

from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.backoffice.visitor.models import Visitor
from smarter.apps.backoffice.visitor.visitors.identity import VISITOR_HEADER
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.frontoffice.llmclient.models import LLMClient

VISITOR_ID = "a1B2c3D4e5F6g7H8i9J0kL"
"""A visitor's random id, as the chat makes it."""

OTHER_VISITOR_ID = "zZyYxXwWvVuUtTsSrRqQ"
"""Another visitor's random id, or the same signed-in user's in another browser."""


def chat_request(visitor_id: Optional[str] = VISITOR_ID) -> HttpRequest:
    """A request of the chat, with the visitor's id when the page says they agreed to a profile."""
    headers = {}
    if visitor_id is not None:
        headers[VISITOR_HEADER] = visitor_id
    request = RequestFactory().post("/config/", headers=headers)
    return request


def required_pk(visitor: Optional[Visitor]) -> int:
    """The visitor's id, which the test expects to exist."""
    assert visitor is not None
    return visitor.pk


class VisitorsTestBase(TestAccountMixin):
    """An LLMClient that profiles its visitors, kept 30 days, and a way to start chat sessions with it."""

    def setUp(self):
        super().setUp()
        self.llmclient = LLMClient.objects.create(
            name=f"test_visitors_{self.hash_suffix}",
            user_profile=self.user_profile,
            feedback_buttons=True,
            profile={"enabled": True, "retentionDays": 30},
        )
        self.addCleanup(LLMClient.objects.filter(pk=self.llmclient.pk).delete)
        self.addCleanup(Visitor.objects.filter(llmclient=self.llmclient).delete)
        self.addCleanup(Prompt.objects.filter(llmclient=self.llmclient).delete)

    def create_prompt(self, end_user: str = "") -> Prompt:
        """A chat session with the LLMClient."""
        prompt = Prompt.objects.create(
            session_key=secrets.token_hex(32),
            user_profile=self.user_profile,
            llmclient=self.llmclient,
            end_user=end_user,
            ip_address="192.1.1.1",
            user_agent="unit test",
            url="https://www.example.com",
        )
        return prompt
