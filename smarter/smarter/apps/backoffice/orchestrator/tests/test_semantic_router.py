"""
Test :mod:`smarter.apps.backoffice.orchestrator.semantic_router`: choosing the LLMClient that an objective is about.

The embeddings are faked, so no LLM provider is called. A run from start to finish is tested in ``test_runtime``.
"""

from contextlib import contextmanager
from typing import Optional
from unittest.mock import patch

from smarter.apps.backoffice.orchestrator import semantic_router
from smarter.apps.backoffice.orchestrator.manifest.models.orchestrator.spec import (
    SAMOrchestratorHarnessRoute,
)
from smarter.apps.backoffice.orchestrator.models import (
    OrchestrationRun,
    Orchestrator,
    OrchestratorHarness,
)
from smarter.apps.backoffice.orchestrator.models.orchestrator import (
    OrchestrationStrategy,
)
from smarter.apps.backoffice.provider.const import DEFAULT_EMBEDDING_MODEL
from smarter.apps.backoffice.provider.services.semantic import (
    ProviderEmbedder,
    SemanticError,
)
from smarter.apps.core.account.models.budget import SmarterBudgetExceededError
from smarter.apps.core.account.tests.base_classes import TestAccountQueuedTasksMixin
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.journal.enum import (
    SmarterJournalCliCommands,
    SmarterJournalThings,
)
from smarter.apps.core.journal.tests.base_classes import TestJournalQueuedTasksMixin
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.lib.typing import SmarterDictType

from .base_classes import FakeEmbedder

OBJECTIVE = "billing: my invoice is wrong"


def route(*utterances: str, threshold: float = 0.3, fallback: bool = False) -> SAMOrchestratorHarnessRoute:
    """A route."""
    return SAMOrchestratorHarnessRoute(utterances=list(utterances), threshold=threshold, fallback=fallback)


class TestSemanticRouter(TestAccountMixin, TestAccountQueuedTasksMixin, TestJournalQueuedTasksMixin):
    """Test the choice, and that it is authorized, journaled and charged."""

    orchestrator: Orchestrator
    harnesses: list[OrchestratorHarness]

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.orchestrator = Orchestrator.objects.create(
            name=f"test_semantic_{cls.hash_suffix}",
            user_profile=cls.user_profile,
            strategy=OrchestrationStrategy.SEMANTIC_ROUTER,
        )
        cls.harnesses = []
        for order, topic in enumerate(("billing", "support")):
            llmclient = LLMClient.objects.create(
                name=f"test_semantic_{topic}_{cls.hash_suffix}", user_profile=cls.user_profile, deployed=False
            )
            harness = OrchestratorHarness.objects.create(
                orchestrator=cls.orchestrator,
                llmclient=llmclient,
                execution_order=order,
                config={"utterances": [f"{topic}: an example of {cls.hash_suffix}"]},
            )
            cls.harnesses.append(harness)

    @classmethod
    def tearDownClass(cls):
        llmclient_ids = [harness.llmclient.pk for harness in cls.harnesses]
        Orchestrator.objects.filter(pk=cls.orchestrator.pk).delete()
        LLMClient.objects.filter(pk__in=llmclient_ids).delete()
        super().tearDownClass()

    def new_run(self, objective: str = OBJECTIVE) -> OrchestrationRun:
        """A run that another member of the account started."""
        run = OrchestrationRun.objects.create(
            orchestrator=self.orchestrator, objective=objective, started_by=self.non_admin_user_profile
        )
        self.addCleanup(run.delete)
        return run

    @contextmanager
    def embedder(self, embedder: FakeEmbedder):
        """Embed with the fake, with the journal on, and forget what was queued before."""
        self.forget_account_tasks()
        self.journal_tasks["create_journal_entry"].delay.reset_mock()
        with (
            patch.object(ProviderEmbedder, "for_user", return_value=embedder) as for_user,
            patch("smarter.apps.core.account.billing.model_calls.journal_is_enabled", return_value=True),
        ):
            yield for_user

    def journal_entries(self) -> list[SmarterDictType]:
        """The payload of each journal entry that was queued."""
        delay = self.journal_tasks["create_journal_entry"].delay
        return [call.args[0] for call in delay.call_args_list]

    def test_best_route(self):
        """The highest score that reaches its own route's threshold wins, the first of equals, else the fallback."""
        low = route("a")
        strict = route("b", threshold=0.9)
        fallback = route(fallback=True)
        cases: tuple[tuple[list[SAMOrchestratorHarnessRoute], list[Optional[float]], Optional[int]], ...] = (
            ([low, strict], [0.4, 0.8], 0),
            ([low, strict], [0.4, 0.95], 1),
            ([low, low], [0.5, 0.5], 0),
            ([low, fallback], [0.1, None], 1),
            ([low, strict], [0.1, 0.8], None),
        )
        for routes, scores, expected in cases:
            with self.subTest(scores=scores):
                self.assertEqual(semantic_router.best_route(routes, scores), expected)

    def test_choose_harness(self):
        """The LLMClient whose example prompts match is chosen, with the owner's Provider."""
        run = self.new_run()
        with self.embedder(FakeEmbedder()) as for_user:
            chosen = semantic_router.choose_harness(run, self.harnesses)
        self.assertEqual(chosen, self.harnesses[0])
        self.assertEqual(for_user.call_args.args[1], self.admin_user.username)

    def test_the_choice_is_journaled_and_charged(self):
        """The entry holds each route's score and who started the run, not the objective; its charges carry its key."""
        run = self.new_run()
        embedder = FakeEmbedder()
        with self.embedder(embedder):
            semantic_router.choose_harness(run, self.harnesses)
        [entry] = self.journal_entries()
        self.assertEqual(entry["thing"], SmarterJournalThings.ORCHESTRATOR.value)
        self.assertEqual(entry["command"], SmarterJournalCliCommands.PROMPT.value)
        self.assertEqual(entry["resource_locator"], self.orchestrator.record_locator)
        self.assertEqual(entry["user_id"], self.non_admin_user.pk)
        self.assertEqual(entry["request"]["run"], run.pk)
        self.assertNotIn("invoice", str(entry))
        names = [harness.llmclient.name for harness in self.harnesses]
        self.assertEqual(entry["response"]["chosen"], names[0])
        self.assertEqual(entry["response"]["scores"], {names[0]: 1.0, names[1]: 0.0})

        charges = self.account_calls("create_charge")
        expected = [
            self.orchestrator.record_locator,
            self.user_profile.record_locator,
            self.account.record_locator,
            embedder.locator,
        ]
        self.assertEqual([charge["resource_locator"] for charge in charges], expected)
        for charge in charges:
            self.assertEqual(charge["journal_key"], entry["key"])
            self.assertEqual(charge["model"], DEFAULT_EMBEDDING_MODEL)
            self.assertEqual(charge["total_tokens"], embedder.total_tokens)

    def test_no_route_matches(self):
        """An objective that matches no route fails, without a fallback, and is still journaled and charged."""
        with self.embedder(FakeEmbedder()):
            with self.assertRaisesRegex(semantic_router.SemanticRouterError, "No route matches"):
                semantic_router.choose_harness(self.new_run("something else"), self.harnesses)
        [entry] = self.journal_entries()
        self.assertIsNone(entry["response"]["chosen"])
        self.assertEqual(len(self.account_calls("create_charge")), 4)

    def test_a_budget_forbids_the_call(self):
        """A budget that has run out stops the choice before the embeddings call."""
        embedder = FakeEmbedder()
        exceeded = SmarterBudgetExceededError("The budget is spent.", resource_locator="orchestrator-x")
        with (
            self.embedder(embedder),
            patch.object(semantic_router, "charge_authorization", side_effect=exceeded) as authorize,
        ):
            with self.assertRaises(SmarterBudgetExceededError):
                semantic_router.choose_harness(self.new_run(), self.harnesses)
        self.assertEqual(embedder.texts, [])
        locators = authorize.call_args.args[0]
        self.assertIn(self.non_admin_user_profile.record_locator, locators)
        self.assertIn(self.account.record_locator, locators)

    def test_failures(self):
        """A missing Provider, and a failed call, fail the choice; a call that cost nothing isn't charged."""
        run = self.new_run()
        with patch.object(ProviderEmbedder, "for_user", side_effect=SemanticError("not found")):
            with self.assertRaisesRegex(semantic_router.SemanticRouterError, "could not be routed"):
                semantic_router.choose_harness(run, self.harnesses)
        with self.embedder(FakeEmbedder(fail_after=0)):
            with self.assertRaisesRegex(semantic_router.SemanticRouterError, "could not be routed"):
                semantic_router.choose_harness(run, self.harnesses)
            self.assertEqual(self.account_calls("create_charge"), [])

    def test_a_partial_failure_is_charged(self):
        """The objective's tokens are charged when the call for an uncached route fails."""
        harness = self.harnesses[0]
        config = {"utterances": [f"billing: never embedded before {self.hash_suffix}"]}
        with self.embedder(FakeEmbedder(fail_after=1)), patch.object(harness, "config", config):
            with self.assertRaises(semantic_router.SemanticRouterError):
                semantic_router.choose_harness(self.new_run(), [harness])
        [entry] = self.journal_entries()
        self.assertEqual(entry["response"]["scores"], {})
        self.assertEqual(len(self.account_calls("create_charge")), 4)

    def test_a_long_objective_is_cut(self):
        """Only the start of a long objective is embedded."""
        embedder = FakeEmbedder()
        objective = OBJECTIVE + "x" * semantic_router.MAX_ROUTED_CHARACTERS
        with self.embedder(embedder):
            semantic_router.choose_harness(self.new_run(objective), self.harnesses)
        self.assertEqual(embedder.texts[0], objective[: semantic_router.MAX_ROUTED_CHARACTERS])

    def test_an_invalid_route(self):
        """A harness whose config became invalid after its manifest was applied fails the choice."""
        with patch.object(self.harnesses[1], "config", {}):
            with self.assertRaisesRegex(semantic_router.SemanticRouterError, "config.utterances"):
                semantic_router.choose_harness(self.new_run(), self.harnesses)
