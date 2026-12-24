"""Test :mod:`smarter.apps.backoffice.visitor.visitors.sessions`."""

from django.utils import timezone

from smarter.apps.backoffice.prompt.models.prompt import (
    get_cached_prompt_by_session_key,
)
from smarter.apps.backoffice.visitor.models import Visitor
from smarter.apps.backoffice.visitor.visitors.identity import visitor_key
from smarter.apps.backoffice.visitor.visitors.sessions import (
    LAST_SEEN_PRECISION,
    link_visitor,
)
from smarter.apps.frontoffice.llmclient.end_users import end_user_key
from smarter.apps.frontoffice.llmclient.models import LLMClient

from .base import (
    OTHER_VISITOR_ID,
    VISITOR_ID,
    VisitorsTestBase,
    chat_request,
    required_pk,
)


class TestSessions(VisitorsTestBase):
    """Test linking chat sessions to their visitors, and unlinking them."""

    def test_an_anonymous_visitor_who_agreed(self):
        prompt = self.create_prompt()
        visitor = link_visitor(chat_request(), prompt)
        assert visitor is not None
        self.assertEqual(visitor.key, visitor_key(self.llmclient.pk, VISITOR_ID))
        self.assertFalse(visitor.signed_in)
        prompt.refresh_from_db()
        self.assertEqual(prompt.visitor, visitor)
        # their next session names the same visitor.
        other = self.create_prompt()
        self.assertEqual(link_visitor(chat_request(), other), visitor)
        self.assertEqual(Visitor.objects.filter(llmclient=self.llmclient).count(), 1)

    def test_a_signed_in_user_who_agreed(self):
        """The profile follows a signed-in user from device to device: their id in each browser differs."""
        end_user = end_user_key(self.llmclient.pk, "user-42")
        visitor = link_visitor(chat_request(), self.create_prompt(end_user=end_user))
        assert visitor is not None
        self.assertEqual(visitor.key, end_user)
        self.assertTrue(visitor.signed_in)
        on_a_phone = link_visitor(chat_request(OTHER_VISITOR_ID), self.create_prompt(end_user=end_user))
        self.assertEqual(on_a_phone, visitor)

    def test_no_consent_profiles_nobody(self):
        prompt = self.create_prompt()
        self.assertIsNone(link_visitor(chat_request(None), prompt))
        self.assertFalse(Visitor.objects.filter(llmclient=self.llmclient).exists())
        prompt.refresh_from_db()
        self.assertIsNone(prompt.visitor)

    def test_withdrawn_consent_unlinks_the_session(self):
        """The session stops teaching the profile, which stays until it is forgotten or expires."""
        prompt = self.create_prompt()
        visitor = link_visitor(chat_request(), prompt)
        get_cached_prompt_by_session_key(prompt.session_key)
        self.assertIsNone(link_visitor(chat_request(None), prompt))
        prompt.refresh_from_db()
        self.assertIsNone(prompt.visitor)
        self.assertTrue(Visitor.objects.filter(pk=required_pk(visitor)).exists())
        # the session's cached copy no longer names the visitor.
        self.assertIsNone(get_cached_prompt_by_session_key(prompt.session_key).visitor)

    def test_an_llmclient_that_keeps_no_profiles(self):
        for profile in (None, {"enabled": False}):
            with self.subTest(profile=profile):
                LLMClient.objects.filter(pk=self.llmclient.pk).update(profile=profile)
                self.llmclient.refresh_from_db()
                self.assertIsNone(link_visitor(chat_request(), self.create_prompt()))
        self.assertFalse(Visitor.objects.filter(llmclient=self.llmclient).exists())

    def test_an_llmclient_that_only_remembers(self):
        """An LLMClient that remembers facts, without keeping profiles, has visitors too."""
        LLMClient.objects.filter(pk=self.llmclient.pk).update(profile=None, memory={"enabled": True})
        self.llmclient.refresh_from_db()
        visitor = link_visitor(chat_request(), self.create_prompt())
        assert visitor is not None
        self.assertEqual(visitor.key, visitor_key(self.llmclient.pk, VISITOR_ID))

    def test_the_last_visit_is_kept_roughly(self):
        """A visit writes last_seen_at only when it is staler than LAST_SEEN_PRECISION, so that each prompt needn't."""
        prompt = self.create_prompt()
        visitor = link_visitor(chat_request(), prompt)
        assert visitor is not None
        recently = timezone.now() - LAST_SEEN_PRECISION / 2
        Visitor.objects.filter(pk=visitor.pk).update(last_seen_at=recently)
        link_visitor(chat_request(), prompt)
        visitor.refresh_from_db()
        self.assertEqual(visitor.last_seen_at, recently)
        long_ago = timezone.now() - LAST_SEEN_PRECISION * 2
        Visitor.objects.filter(pk=visitor.pk).update(last_seen_at=long_ago)
        link_visitor(chat_request(), prompt)
        visitor.refresh_from_db()
        self.assertGreater(visitor.last_seen_at, long_ago)
