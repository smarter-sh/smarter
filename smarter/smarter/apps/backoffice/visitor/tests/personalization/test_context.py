"""Test :mod:`smarter.apps.backoffice.visitor.personalization.context`."""

import secrets

from django.utils import timezone

from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.backoffice.visitor.models import Visitor, VisitorPreference
from smarter.apps.backoffice.visitor.personalization.context import (
    Preference,
    VisitorProfile,
    current_visitor_profile,
    load_visitor_profile,
    visitor_profile_context,
)
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.frontoffice.llmclient.models import LLMClient


class TestVisitorProfile(TestAccountMixin):
    """Test loading a visitor's profile for a prompt, and holding it while the prompt runs."""

    def setUp(self):
        super().setUp()
        self.llmclient = LLMClient.objects.create(
            name=f"test_personalization_{self.hash_suffix}",
            user_profile=self.user_profile,
            feedback_buttons=True,
            profile={"enabled": True},
        )
        self.addCleanup(LLMClient.objects.filter(pk=self.llmclient.pk).delete)
        now = timezone.now()
        self.visitor = Visitor.objects.create(
            llmclient=self.llmclient, key=secrets.token_hex(32), consented_at=now, last_seen_at=now
        )
        self.addCleanup(Visitor.objects.filter(pk=self.visitor.pk).delete)
        VisitorPreference.objects.create(visitor=self.visitor, trait="tone", value="warm", likes=3, dislikes=1)
        self.prompt = Prompt.objects.create(
            name=f"test_personalization_{self.hash_suffix}",
            session_key=secrets.token_hex(32),
            user_profile=self.user_profile,
            llmclient=self.llmclient,
            visitor=self.visitor,
            ip_address="192.1.1.1",
            user_agent="unit test",
            url="https://www.example.com",
        )
        self.addCleanup(Prompt.objects.filter(pk=self.prompt.pk).delete)

    def test_load_visitor_profile(self):
        profile = load_visitor_profile(self.prompt)
        assert profile is not None
        self.assertEqual((profile.llmclient_id, profile.visitor_id), (self.llmclient.pk, self.visitor.pk))
        self.assertEqual(profile.preferences, (Preference(trait="tone", value="warm", likes=3, dislikes=1),))
        self.assertEqual(profile.net("tone", "warm"), 2)
        self.assertEqual(profile.net("tone", "formal"), 0)
        self.assertFalse(profile.is_empty())

    def test_no_profile(self):
        """A session without a visitor, or an LLMClient whose owner turned profiles off, has no profile."""
        self.assertIsNone(load_visitor_profile(None))
        Prompt.objects.filter(pk=self.prompt.pk).update(visitor=None)
        self.prompt.refresh_from_db()
        self.assertIsNone(load_visitor_profile(self.prompt))
        Prompt.objects.filter(pk=self.prompt.pk).update(visitor=self.visitor)
        LLMClient.objects.filter(pk=self.llmclient.pk).update(profile={"enabled": False})
        self.prompt.refresh_from_db()
        self.prompt.llmclient.refresh_from_db()
        self.assertIsNone(load_visitor_profile(self.prompt))

    def test_visitor_profile_context(self):
        profile = VisitorProfile(llmclient_id=1, visitor_id=2)
        self.assertIsNone(current_visitor_profile())
        with visitor_profile_context(profile):
            self.assertIs(current_visitor_profile(), profile)
            self.assertTrue(profile.is_empty())
        self.assertIsNone(current_visitor_profile())
