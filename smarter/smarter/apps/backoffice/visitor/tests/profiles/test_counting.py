"""Test :mod:`smarter.apps.backoffice.visitor.profiles.counting`, from a vote on an answer with a text, an image and a tool call."""

import secrets
from unittest.mock import patch

from django.utils import timezone

from smarter.apps.backoffice.prompt.models import (
    Feedback,
    Prompt,
    PromptHistory,
    PromptToolCall,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    identified,
    message_id_of,
)
from smarter.apps.backoffice.visitor.models import (
    ContentDossier,
    Visitor,
    VisitorPreference,
)
from smarter.apps.backoffice.visitor.profiles.counting import count_profile
from smarter.apps.backoffice.visitor.profiles.tools import MCPCLIENT_LOCATOR_PREFIX
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.lib import json
from smarter.lib.openai.messages import assistant_message, tool_message, user_message

from .data import IMAGE_URL, fake_analysis, tool_call


class TestCountProfile(TestAccountMixin):
    """Test counting a visitor's profile from a vote on an answer with a text, an image and a tool call."""

    def setUp(self):
        super().setUp()
        self.llmclient = LLMClient.objects.create(
            name=f"test_profiles_{self.hash_suffix}",
            user_profile=self.user_profile,
            feedback_buttons=True,
            profile={"enabled": True, "rankedTools": []},
        )
        self.addCleanup(LLMClient.objects.filter(pk=self.llmclient.pk).delete)
        self.addCleanup(ContentDossier.objects.filter(llmclient=self.llmclient).delete)
        now = timezone.now()
        self.visitor = Visitor.objects.create(
            llmclient=self.llmclient, key="v" * 64, consented_at=now, last_seen_at=now
        )
        self.addCleanup(Visitor.objects.filter(pk=self.visitor.pk).delete)
        self.prompt = Prompt.objects.create(
            name=f"test_profiles_{self.hash_suffix}",
            session_key=secrets.token_hex(32),
            user_profile=self.user_profile,
            llmclient=self.llmclient,
            visitor=self.visitor,
            ip_address="192.1.1.1",
            user_agent="unit test",
            url="https://www.example.com",
        )
        self.addCleanup(Prompt.objects.filter(pk=self.prompt.pk).delete)
        calling = identified(assistant_message(None, [tool_call("c1", "search_images", {"style": "photo"})]))
        self.answer = identified(assistant_message(f"A calm lake. ![lake]({IMAGE_URL})"))
        thread = [user_message("Show me a lake."), calling, tool_message("[]", "c1"), self.answer]
        PromptHistory.objects.create(prompt=self.prompt, request={}, response={}, messages=thread)
        PromptToolCall.objects.create(
            prompt=self.prompt,
            function_name="search_images",
            function_args=json.dumps({"style": "photo", "query": "a calm alpine lake at sunset"}),
            message_id=message_id_of(calling),
            resource_locator="imagesearchplugin-rabc",
        )

    def vote(self, vote: str) -> None:
        """The visitor's vote on the answer, which replaces their last."""
        Feedback.objects.update_or_create(
            prompt=self.prompt, message_id=message_id_of(self.answer), defaults={"vote": vote}
        )

    def profile(self) -> dict[tuple[str, str], tuple[int, int]]:
        """The visitor's profile: each trait's value, and its likes and dislikes."""
        rows = VisitorPreference.objects.filter(visitor=self.visitor)
        return {(row.trait, row.value): (row.likes, row.dislikes) for row in rows}

    def count(self) -> int:
        """Count the profile, with a fake LLM and no charges."""
        with (
            patch("smarter.apps.backoffice.visitor.dossiers.analysis.analysis_completion", side_effect=fake_analysis),
            patch("smarter.apps.backoffice.visitor.dossiers.analysis.charge_analysis"),
        ):
            return count_profile(self.visitor)

    def test_a_like(self):
        self.vote(Feedback.Votes.LIKE)
        self.assertEqual(self.count(), 5)
        expected = {
            ("tone", "warm"): (1, 0),
            ("site", "example.com"): (1, 0),
            ("subject", "landscape"): (1, 0),
            ("style", "photo"): (1, 0),
            ("tool:search_images:style", "photo"): (1, 0),
        }
        self.assertEqual(self.profile(), expected)

    def test_a_changed_vote_counts_as_it_is_now(self):
        self.vote(Feedback.Votes.LIKE)
        self.count()
        self.vote(Feedback.Votes.DISLIKE)
        self.count()
        self.assertEqual(self.profile()[("tone", "warm")], (0, 1))
        Feedback.objects.filter(prompt=self.prompt).delete()
        self.assertEqual(self.count(), 0)
        self.assertEqual(self.profile(), {})

    def test_a_vote_of_no_opinion_moves_no_preference(self):
        self.vote(Feedback.Votes.NEUTRAL)
        self.assertEqual(self.count(), 0)
        self.assertEqual(self.profile(), {})

    def test_each_content_is_analyzed_once(self):
        self.vote(Feedback.Votes.LIKE)
        with (
            patch(
                "smarter.apps.backoffice.visitor.dossiers.analysis.analysis_completion", side_effect=fake_analysis
            ) as completion,
            patch("smarter.apps.backoffice.visitor.dossiers.analysis.charge_analysis"),
        ):
            count_profile(self.visitor)
            count_profile(self.visitor)
        self.assertEqual(completion.call_count, 2)

    def test_analyses_wait_for_the_next_count(self):
        """A count analyzes MAXIMUM_ANALYSES dossiers at most, and counts the traits that it knows."""
        self.vote(Feedback.Votes.LIKE)
        with patch("smarter.apps.backoffice.visitor.profiles.counter.MAXIMUM_ANALYSES", 0):
            self.count()
        self.assertEqual(self.profile(), {("tool:search_images:style", "photo"): (1, 0)})
        self.assertEqual(ContentDossier.objects.filter(llmclient=self.llmclient, analyzed_at__isnull=True).count(), 2)

    def test_a_vote_on_a_message_that_is_gone(self):
        Feedback.objects.create(prompt=self.prompt, message_id="gone", vote=Feedback.Votes.LIKE)
        self.assertEqual(self.count(), 0)

    def test_an_mcp_tool_counts_only_when_ranked(self):
        PromptToolCall.objects.filter(prompt=self.prompt).update(resource_locator=f"{MCPCLIENT_LOCATOR_PREFIX}rabc")
        self.vote(Feedback.Votes.LIKE)
        self.count()
        self.assertNotIn(("tool:search_images:style", "photo"), self.profile())
        LLMClient.objects.filter(pk=self.llmclient.pk).update(
            profile={"enabled": True, "rankedTools": ["search_images"]}
        )
        self.visitor.refresh_from_db()
        self.count()
        self.assertIn(("tool:search_images:style", "photo"), self.profile())
