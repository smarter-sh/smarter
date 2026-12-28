"""Test :mod:`smarter.apps.backoffice.prompt.chat_sessions`, which counts chat sessions for the core apps."""

from uuid import uuid4

from smarter.apps.backoffice.prompt.chat_sessions import chat_session_count
from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.core.account.membership.leave_account import (
    CHAT_SESSIONS_NAME,
    OwnedCount,
    owned_in_account,
)
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.frontoffice.llmclient.models import LLMClient


class TestChatSessionCount(TestAccountMixin):
    """Test the count of a user's chat sessions, which an administrator sees before removing the user."""

    def test_count(self):
        """Only the user's own sessions in the account are counted."""
        profile = self.non_admin_user_profile
        llmclient = LLMClient.objects.create(name=f"chat_sessions_{uuid4().hex[:8]}", user_profile=self.user_profile)
        self.addCleanup(LLMClient.objects.filter(pk=llmclient.pk).delete)
        before = chat_session_count(profile)
        for owner in (profile, profile, self.user_profile):
            session_key = uuid4().hex
            prompt = Prompt.objects.create(
                name=session_key,
                session_key=session_key,
                user_profile=owner,
                llmclient=llmclient,
                ip_address="127.0.0.1",
                user_agent="test",
                url="http://localhost/",
            )
            self.addCleanup(Prompt.objects.filter(pk=prompt.pk).delete)
        self.assertEqual(chat_session_count(profile), before + 2)
        self.assertIn(OwnedCount(name=CHAT_SESSIONS_NAME, count=before + 2), owned_in_account(profile))

    def test_the_name_is_the_models(self):
        """The account app shows the sessions under the model's own plural name."""
        self.assertEqual(CHAT_SESSIONS_NAME, str(Prompt._meta.verbose_name_plural))
