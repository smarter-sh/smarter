"""Test the visitors whose tastes an LLMClient profiles: see :mod:`smarter.apps.prompt.visitors`."""

import secrets
from datetime import timedelta
from typing import Optional

from django.http import HttpRequest
from django.test import RequestFactory
from django.utils import timezone

from smarter.apps.account.tests.mixins import TestAccountMixin
from smarter.apps.llmclient.end_users import end_user_key
from smarter.apps.llmclient.manifest.models.llmclient.profile import (
    DEFAULT_RETENTION_DAYS,
)
from smarter.apps.llmclient.models import LLMClient
from smarter.apps.prompt.models import Prompt, Visitor, VisitorPreference
from smarter.apps.prompt.models.prompt import get_cached_prompt_by_session_key
from smarter.apps.prompt.visitors import (
    LAST_SEEN_PRECISION,
    VISITOR_HEADER,
    consented_visitor_id,
    forget_visitor,
    link_visitor,
    purge_expired_visitors,
    requested_visitor_key,
    retention_days,
    visitor_key,
)

VISITOR_ID = "a1B2c3D4e5F6g7H8i9J0kL"
"""A visitor's random id, as the chat makes it."""


def chat_request(visitor_id: Optional[str] = VISITOR_ID) -> HttpRequest:
    """A request of the chat, with the visitor's id when the page says they agreed to a profile."""
    headers = {}
    if visitor_id is not None:
        headers[VISITOR_HEADER] = visitor_id
    request = RequestFactory().post("/config/", headers=headers)
    return request


class TestVisitors(TestAccountMixin):
    """Test recognizing, profiling and forgetting an LLMClient's visitors."""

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

    def test_visitor_key(self):
        """The key is a keyed hash of the LLMClient and the id, so a visitor of two LLMClients is two visitors."""
        key = visitor_key(self.llmclient.pk, VISITOR_ID)
        self.assertEqual(len(key), 64)
        self.assertNotIn(VISITOR_ID, key)
        self.assertEqual(key, visitor_key(self.llmclient.pk, VISITOR_ID))
        self.assertNotEqual(key, visitor_key(self.llmclient.pk + 1, VISITOR_ID))
        self.assertNotEqual(key, end_user_key(self.llmclient.pk, VISITOR_ID))

    def test_consented_visitor_id(self):
        self.assertEqual(consented_visitor_id(chat_request()), VISITOR_ID)
        self.assertIsNone(consented_visitor_id(chat_request(None)))
        self.assertIsNone(consented_visitor_id(chat_request("  ")))
        for bad in ("short", "has spaces in it, so no", "x" * 129, "semi;colons;are;not;ids"):
            with self.subTest(bad=bad):
                self.assertIsNone(consented_visitor_id(chat_request(bad)))

    def test_requested_visitor_key(self):
        """A signed-in user is their end_user hash, an anonymous visitor their id's hash, and consent comes first."""
        self.assertEqual(
            requested_visitor_key(chat_request(), self.llmclient, ""), visitor_key(self.llmclient.pk, VISITOR_ID)
        )
        self.assertEqual(requested_visitor_key(chat_request(), self.llmclient, "e" * 64), "e" * 64)
        self.assertIsNone(requested_visitor_key(chat_request(None), self.llmclient, "e" * 64))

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
        on_a_phone = link_visitor(chat_request("zZyYxXwWvVuUtTsSrRqQ"), self.create_prompt(end_user=end_user))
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

    def test_forget_visitor(self):
        """Forgetting deletes the visitor and their profile, and leaves their sessions."""
        prompt = self.create_prompt()
        visitor = link_visitor(chat_request(), prompt)
        assert visitor is not None
        VisitorPreference.objects.create(visitor=visitor, trait="tone", value="warm", likes=3)
        get_cached_prompt_by_session_key(prompt.session_key)
        self.assertTrue(forget_visitor(chat_request(), self.llmclient, ""))
        self.assertFalse(Visitor.objects.filter(pk=visitor.pk).exists())
        self.assertFalse(VisitorPreference.objects.filter(visitor_id=visitor.pk).exists())
        prompt.refresh_from_db()
        self.assertIsNone(prompt.visitor)
        self.assertIsNone(get_cached_prompt_by_session_key(prompt.session_key).visitor)
        # nothing is left to forget.
        self.assertFalse(forget_visitor(chat_request(), self.llmclient, ""))

    def test_forget_needs_the_visitor(self):
        link_visitor(chat_request(), self.create_prompt())
        self.assertFalse(forget_visitor(chat_request(None), self.llmclient, ""))
        self.assertFalse(forget_visitor(chat_request("zZyYxXwWvVuUtTsSrRqQ"), self.llmclient, ""))
        self.assertEqual(Visitor.objects.filter(llmclient=self.llmclient).count(), 1)

    def test_retention_days(self):
        self.assertEqual(retention_days(self.llmclient), 30)
        self.llmclient.profile = None
        self.assertEqual(retention_days(self.llmclient), DEFAULT_RETENTION_DAYS)

    def test_purge_expired_visitors(self):
        prompt = self.create_prompt()
        expired = link_visitor(chat_request(), prompt)
        current = link_visitor(chat_request("zZyYxXwWvVuUtTsSrRqQ"), self.create_prompt())
        assert expired is not None and current is not None
        Visitor.objects.filter(pk=expired.pk).update(last_seen_at=timezone.now() - timedelta(days=31))
        Visitor.objects.filter(pk=current.pk).update(last_seen_at=timezone.now() - timedelta(days=29))
        get_cached_prompt_by_session_key(prompt.session_key)
        self.assertEqual(purge_expired_visitors(), 1)
        self.assertFalse(Visitor.objects.filter(pk=expired.pk).exists())
        self.assertTrue(Visitor.objects.filter(pk=current.pk).exists())
        self.assertIsNone(get_cached_prompt_by_session_key(prompt.session_key).visitor)
        self.assertEqual(purge_expired_visitors(), 0)


def required_pk(visitor: Optional[Visitor]) -> int:
    """The visitor's id, which the test expects to exist."""
    assert visitor is not None
    return visitor.pk
