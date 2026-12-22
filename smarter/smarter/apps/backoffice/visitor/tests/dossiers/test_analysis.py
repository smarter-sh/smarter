"""Test :mod:`smarter.apps.backoffice.visitor.dossiers.analysis`: analyzing, journaling and charging, with a fake LLM."""

import secrets
from unittest.mock import patch

from django.utils import timezone

from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.backoffice.visitor.dossiers.analysis import (
    analyze,
    charge_analysis,
    dossier_for,
)
from smarter.apps.backoffice.visitor.dossiers.analyst import DossierAnalysisError
from smarter.apps.backoffice.visitor.models import ContentDossier
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.journal.enum import SmarterJournalThings
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.lib import json

from .data import IMAGE_URL, USAGE

MODULE = "smarter.apps.backoffice.visitor.dossiers.analysis"


class TestDossierAnalysis(TestAccountMixin):
    """Test analyzing, journaling and charging, with a fake LLM."""

    def setUp(self):
        super().setUp()
        self.llmclient = LLMClient.objects.create(
            name=f"test_dossiers_{self.hash_suffix}", user_profile=self.user_profile
        )
        self.addCleanup(LLMClient.objects.filter(pk=self.llmclient.pk).delete)
        self.addCleanup(ContentDossier.objects.filter(llmclient=self.llmclient).delete)
        self.prompt = Prompt.objects.create(
            name=f"test_dossiers_{self.hash_suffix}",
            session_key=secrets.token_hex(32),
            user_profile=self.user_profile,
            llmclient=self.llmclient,
            ip_address="192.1.1.1",
            user_agent="unit test",
            url="https://www.example.com",
        )
        self.addCleanup(Prompt.objects.filter(pk=self.prompt.pk).delete)

    def dossier(self, kind: str, value: str) -> ContentDossier:
        """A dossier that waits for its analysis."""
        dossier = dossier_for(self.prompt, kind, value, analyze_now=False)
        assert dossier is not None
        return dossier

    def test_a_chart_needs_no_llm(self):
        dossier = self.dossier(ContentDossier.Kinds.CHART, "pie title Pets")
        with patch(f"{MODULE}.analysis_completion") as completion:
            analyze(self.prompt, dossier, "pie title Pets")
        completion.assert_not_called()
        dossier.refresh_from_db()
        self.assertEqual(dossier.traits, {"chart": ["pie"]})
        self.assertIsNotNone(dossier.analyzed_at)

    def test_a_text(self):
        dossier = self.dossier(ContentDossier.Kinds.TEXT, "A warm answer.")
        reply = json.dumps({"tone": "warm", "length": "short"})
        with (
            patch(f"{MODULE}.analysis_completion", return_value=(reply, USAGE)),
            patch(f"{MODULE}.charge_analysis") as charge,
        ):
            analyze(self.prompt, dossier, "A warm answer.")
        charge.assert_called_once_with(self.prompt, dossier, USAGE)
        dossier.refresh_from_db()
        self.assertEqual(dossier.traits, {"tone": ["warm"], "length": ["short"]})

    def test_an_image(self):
        dossier = self.dossier(ContentDossier.Kinds.IMAGE, IMAGE_URL)
        self.assertEqual(dossier.url, IMAGE_URL)
        reply = json.dumps({"subject": "landscape", "style": "photo"})
        with (
            patch(f"{MODULE}.analysis_completion", return_value=(reply, USAGE)),
            patch(f"{MODULE}.charge_analysis"),
        ):
            analyze(self.prompt, dossier, IMAGE_URL)
        dossier.refresh_from_db()
        self.assertEqual(dossier.traits, {"site": ["example.com"], "subject": ["landscape"], "style": ["photo"]})

    def test_a_failed_analysis_is_not_retried(self):
        """Each piece of content costs one call at most: a failure keeps what the url says, and isn't charged."""
        for kind, value, traits in (
            (ContentDossier.Kinds.IMAGE, IMAGE_URL, {"site": ["example.com"]}),
            (ContentDossier.Kinds.TEXT, "words", {}),
        ):
            with self.subTest(kind=kind):
                dossier = self.dossier(kind, value)
                with (
                    patch(f"{MODULE}.analysis_completion", side_effect=DossierAnalysisError("down")),
                    patch(f"{MODULE}.charge_analysis") as charge,
                ):
                    analyze(self.prompt, dossier, value)
                charge.assert_not_called()
                dossier.refresh_from_db()
                self.assertEqual(dossier.traits, traits)
                self.assertIsNotNone(dossier.analyzed_at)

    def test_dossier_for(self):
        """A piece of content has one dossier, analyzed when asked."""
        first = self.dossier(ContentDossier.Kinds.CHART, "pie title Pets")
        self.assertIsNone(first.analyzed_at)
        second = dossier_for(self.prompt, ContentDossier.Kinds.CHART, "pie title Pets", analyze_now=True)
        assert second is not None
        self.assertEqual(second.pk, first.pk)
        self.assertIsNotNone(second.analyzed_at)

    def test_a_dossier_that_another_count_analyzed_is_not_analyzed_again(self):
        """A count that waited on the dossier's lock finds it analyzed by the other count, and pays for nothing."""
        dossier = self.dossier(ContentDossier.Kinds.TEXT, "words that two visitors liked at once")
        # what this count read before the other count's analysis committed.
        stale = ContentDossier.objects.get(pk=dossier.pk)
        ContentDossier.objects.filter(pk=dossier.pk).update(traits={"tone": ["warm"]}, analyzed_at=timezone.now())
        with (
            patch.object(ContentDossier.objects, "get_or_create", return_value=(stale, False)),
            patch(f"{MODULE}.analyze") as analyze,
        ):
            found = dossier_for(self.prompt, ContentDossier.Kinds.TEXT, "words that two visitors liked at once", True)
        analyze.assert_not_called()
        assert found is not None
        self.assertEqual(found.traits, {"tone": ["warm"]})

    def test_charge_analysis(self):
        dossier = self.dossier(ContentDossier.Kinds.TEXT, "words")
        with (
            patch(f"{MODULE}.journal_model_call", return_value="journal-key") as journal,
            patch(f"{MODULE}.charge_model_call") as charge,
        ):
            charge_analysis(self.prompt, dossier, USAGE)
        journal_kwargs = journal.call_args.kwargs
        self.assertEqual(journal_kwargs["thing"], SmarterJournalThings.PROMPT)
        self.assertEqual(journal_kwargs["resource_locator"], self.prompt.record_locator)
        self.assertEqual(journal_kwargs["request"], {"provider": "openai", "model": "gpt-6-luna", "dossier": "text"})
        locators = charge.call_args.args[0]
        expected = [
            self.llmclient.record_locator,
            "provider-rabc",
            self.user_profile.record_locator,
            self.account.record_locator,
        ]
        self.assertEqual(locators, expected)
        self.assertEqual(charge.call_args.args[1:], (100, 10, 110))
        self.assertEqual(charge.call_args.kwargs["journal_key"], "journal-key")
