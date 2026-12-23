"""
Test how the variants of an LLMClient's A/B test answer its chat sessions: :mod:`smarter.apps.backoffice.prompt.experiments`.

A split test assigns sessions to variants. A side-by-side test pairs a sample of the answers with a variant's.
"""

import secrets
from typing import Optional
from unittest.mock import patch

from django.db import IntegrityError

from smarter.apps.backoffice.prompt.content_choices import (
    VARIANT_KEY,
    content_choice_from_model,
)
from smarter.apps.backoffice.prompt.contract.models import (
    PromptChatApiContentChoiceAnswer,
)
from smarter.apps.backoffice.prompt.experiments import (
    ANSWER_TITLES,
    SIDE_BY_SIDE_QUESTION,
    assign,
    choose_variant,
    is_sampled,
    pair_options,
    picked_answers,
    picked_variant,
    roll,
    save_pick,
    session_settings,
    session_variant,
    settings_of,
    side_by_side_choice,
    side_by_side_experiment,
    side_by_side_variant,
)
from smarter.apps.backoffice.prompt.models import (
    ContentChoice,
    ContentChoiceAnswer,
    ExperimentAssignment,
    Prompt,
)
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.experiment import (
    SAMLLMClientSpecConfigExperiment,
)
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.common.exceptions import SmarterValueError
from smarter.lib.openai.messages import user_message
from smarter.lib.typing import SmarterDictType, required
from smarter.lib.unittest.base_classes import SmarterTestBase

from .base_classes import TestPromptQueuedTasksMixin
from .thread_rows import store_thread

SPLIT: SmarterDictType = {
    "name": "models",
    "mode": "split",
    "variants": [
        {"name": "b", "weight": 30, "prompt": {"defaultModel": "gpt-4o", "defaultTemperature": 0.0}},
        {"name": "c", "weight": 20, "prompt": {"provider": "anthropic", "defaultSystemRole": "Be brief."}},
    ],
}


def split(**changes) -> SAMLLMClientSpecConfigExperiment:
    """The split experiment SPLIT, with these changes."""
    values = {**SPLIT, **changes}
    experiment = SAMLLMClientSpecConfigExperiment.model_validate(values)
    return experiment


class TestChoosingVariants(SmarterTestBase):
    """Test how a number chooses a variant by the weights."""

    def test_the_weights_divide_the_numbers(self):
        experiment = split()
        chosen = {number: choose_variant(experiment, number) for number in range(100)}
        self.assertEqual([chosen[0], chosen[49], chosen[50], chosen[79], chosen[80], chosen[99]], list("aabbcc"))
        self.assertEqual(choose_variant(experiment, 100), "a")

    def test_an_authenticated_person_always_rolls_the_same(self):
        experiment = split()
        number = roll(experiment, "person-key")
        self.assertEqual(roll(experiment, "person-key"), number)
        self.assertIn(number, range(100))
        other = split(name="another_experiment")
        rolls = {roll(other, f"person-{index}") for index in range(50)}
        self.assertGreater(len(rolls), 10)

    def test_an_anonymous_person_rolls_at_random(self):
        with patch("smarter.apps.backoffice.prompt.experiments.split.secrets.randbelow", return_value=42) as randbelow:
            self.assertEqual(roll(split(), ""), 42)
        randbelow.assert_called_once_with(100)


class TestAssigningSessions(TestAccountMixin):
    """Test assigning chat sessions to variants, and the settings that answer them."""

    def setUp(self):
        super().setUp()
        self.llmclient = LLMClient.objects.create(
            name=f"test_experiments_{self.hash_suffix}",
            user_profile=self.user_profile,
            provider="openai",
            default_model="gpt-6-luna",
            default_system_role="You help people choose a course.",
            default_temperature=0.5,
            default_max_tokens=1000,
            experiment=SPLIT,
        )
        self.addCleanup(LLMClient.objects.filter(pk=self.llmclient.pk).delete)

    def session(self, end_user: str = "") -> Prompt:
        """A new chat session of the LLMClient."""
        prompt = Prompt.objects.create(
            session_key=secrets.token_hex(32),
            user_profile=self.user_profile,
            llmclient=self.llmclient,
            ip_address="192.1.1.1",
            user_agent="unit test",
            url="https://www.example.com",
            end_user=end_user,
        )
        return prompt

    def assigned(self, number: int, end_user: str = "") -> tuple[Prompt, Optional[str]]:
        """A new session, assigned with this roll of the dice."""
        prompt = self.session(end_user)
        with patch("smarter.apps.backoffice.prompt.experiments.split.roll", return_value=number):
            variant = assign(prompt, split())
        return prompt, variant

    def test_a_new_session_is_assigned_once(self):
        prompt, variant = self.assigned(60)
        self.assertEqual(variant, "b")
        with patch("smarter.apps.backoffice.prompt.experiments.split.roll", return_value=0):
            self.assertEqual(assign(prompt, split()), "b")
        self.assertEqual(ExperimentAssignment.objects.filter(prompt=prompt).count(), 1)
        self.assertIn("models - b", str(ExperimentAssignment.objects.get(prompt=prompt)))

    def test_a_session_that_started_before_is_not_part_of_it(self):
        prompt = self.session()
        store_thread(prompt, [user_message("Hello")])
        self.assertIsNone(assign(prompt, split()))
        self.assertIsNone(session_variant(prompt))
        self.assertFalse(ExperimentAssignment.objects.filter(prompt=prompt).exists())

    def test_a_new_experiment_assigns_the_session_again(self):
        prompt, _ = self.assigned(10)
        with patch("smarter.apps.backoffice.prompt.experiments.split.roll", return_value=90):
            self.assertEqual(assign(prompt, split(name="prompts")), "c")
        names = set(ExperimentAssignment.objects.filter(prompt=prompt).values_list("experiment", flat=True))
        self.assertEqual(names, {"models", "prompts"})

    def test_a_session_that_another_request_assigned_first(self):
        prompt = self.session()
        ExperimentAssignment.objects.create(prompt=prompt, experiment="models", variant="c")
        with patch.object(ExperimentAssignment.objects, "filter") as filtered:
            filtered.return_value.first.return_value = None
            filtered.return_value.exists.return_value = False
            with patch("smarter.apps.backoffice.prompt.experiments.split.has_started", return_value=False):
                self.assertEqual(assign(prompt, split()), "c")

    def test_the_control_keeps_the_llmclients_settings(self):
        prompt, _ = self.assigned(0)
        settings = session_settings(prompt)
        variant = required(settings.variant, "variant")
        self.assertEqual((variant.experiment, variant.variant, variant.changes), ("models", "a", None))
        self.assertEqual(settings.model, "gpt-6-luna")
        self.assertEqual(settings.temperature, 0.5)

    def test_a_variant_changes_the_settings(self):
        prompt, _ = self.assigned(50)
        settings = session_settings(prompt)
        self.assertEqual((settings.provider, settings.model, settings.temperature), ("openai", "gpt-4o", 0.0))
        self.assertEqual(settings.system_role, "You help people choose a course.")
        self.assertEqual(settings.max_tokens, 1000)
        prompt, _ = self.assigned(85)
        settings = session_settings(prompt)
        self.assertEqual((settings.provider, settings.model), ("anthropic", None))
        self.assertEqual(settings.system_role, "Be brief.")

    def test_a_variant_that_was_removed_gets_the_control(self):
        prompt = self.session()
        ExperimentAssignment.objects.create(prompt=prompt, experiment="models", variant="d")
        settings = session_settings(prompt)
        self.assertEqual(required(settings.variant, "variant").variant, "d")
        self.assertEqual(settings.model, "gpt-6-luna")

    def test_no_split_experiment(self):
        prompt = self.session()
        side_by_side = {
            "name": "models",
            "mode": "sideBySide",
            "variants": [{"name": "b", "prompt": {"defaultModel": "gpt-4o"}}],
        }
        for experiment in (None, side_by_side):
            with self.subTest(experiment=experiment):
                LLMClient.objects.filter(pk=self.llmclient.pk).update(experiment=experiment)
                prompt.llmclient.refresh_from_db()
                settings = session_settings(prompt)
                self.assertIsNone(settings.variant)
                self.assertEqual(settings, settings_of(self.llmclient, None))
        self.assertFalse(ExperimentAssignment.objects.filter(prompt=prompt).exists())

    def test_an_authenticated_person_gets_the_same_variant_in_each_session(self):
        variants = set()
        for _ in range(3):
            prompt = self.session(end_user="person-key")
            variants.add(assign(prompt, split()))
        self.assertEqual(len(variants), 1)

    def test_a_failed_insert_without_a_row_raises(self):
        prompt = self.session()
        with (
            patch.object(ExperimentAssignment.objects, "create", side_effect=IntegrityError),
            self.assertRaises(ExperimentAssignment.DoesNotExist),
        ):
            assign(prompt, split())


SIDE_BY_SIDE: SmarterDictType = {
    "name": "brevity",
    "mode": "sideBySide",
    "sideBySide": {"percent": 25},
    "variants": [{"name": "brief", "prompt": {"defaultSystemRole": "Be brief."}}],
}


class TestSideBySidePairs(TestAccountMixin, TestPromptQueuedTasksMixin):
    """Test sampling a side-by-side experiment's answers, and the pairs, their picks and the answers kept."""

    def setUp(self):
        super().setUp()
        self.llmclient = LLMClient.objects.create(
            name=f"test_side_by_side_{self.hash_suffix}",
            user_profile=self.user_profile,
            provider="openai",
            experiment=SIDE_BY_SIDE,
            feedback_buttons=True,
        )
        self.addCleanup(LLMClient.objects.filter(pk=self.llmclient.pk).delete)
        self.prompt = Prompt.objects.create(
            session_key=secrets.token_hex(32),
            user_profile=self.user_profile,
            llmclient=self.llmclient,
            ip_address="192.1.1.1",
            user_agent="unit test",
            url="https://www.example.com",
        )
        self.addCleanup(Prompt.objects.filter(pk=self.prompt.pk).delete)

    def experiment(self) -> SAMLLMClientSpecConfigExperiment:
        """The LLMClient's side-by-side experiment."""
        return required(side_by_side_experiment(self.llmclient), "experiment")

    def pair(self, message_id: str = "m1", variant_first: bool = False) -> ContentChoice:
        """A pair of answers to the message, the control's and the variant's."""
        randbelow = 1 if variant_first else 0
        with patch("smarter.apps.backoffice.prompt.experiments.side_by_side.secrets.randbelow", return_value=randbelow):
            options = pair_options("The control's answer.", "brief", "Brief.")
        row = ContentChoice.objects.create(
            prompt=self.prompt,
            message_id=message_id,
            kind=ContentChoice.Kinds.PAIR,
            question=SIDE_BY_SIDE_QUESTION,
            options=options,
            min_picks=0,
            max_picks=2,
            experiment="brevity",
        )
        return row

    def pick(self, row: ContentChoice, picks: list[int], no_opinion: bool = False) -> ContentChoice:
        """The pair, once the person picked these answers, or answered that they have no opinion."""
        answer = PromptChatApiContentChoiceAnswer(smarter_message_id=row.message_id, picks=picks, no_opinion=no_opinion)
        save_pick(row, answer)
        # the pick is queued: save it, as the worker would.
        self.save_content_choices()
        return required(side_by_side_choice(self.prompt, row.message_id), "pair")

    def test_the_experiment_needs_feedback(self):
        self.assertEqual(self.experiment().side_by_side_percent(), 25)
        LLMClient.objects.filter(pk=self.llmclient.pk).update(feedback_buttons=False)
        self.llmclient.refresh_from_db()
        self.assertIsNone(side_by_side_experiment(self.llmclient))
        LLMClient.objects.filter(pk=self.llmclient.pk).update(feedback_swipe=True)
        self.llmclient.refresh_from_db()
        self.assertIsNotNone(side_by_side_experiment(self.llmclient))

    def test_a_split_experiment_is_not_side_by_side(self):
        LLMClient.objects.filter(pk=self.llmclient.pk).update(experiment=SPLIT)
        self.llmclient.refresh_from_db()
        self.assertIsNone(side_by_side_experiment(self.llmclient))

    def test_the_percent_samples_the_answers(self):
        with patch("smarter.apps.backoffice.prompt.experiments.side_by_side.secrets.randbelow", return_value=24):
            self.assertTrue(is_sampled(self.experiment()))
        with patch("smarter.apps.backoffice.prompt.experiments.side_by_side.secrets.randbelow", return_value=25):
            self.assertFalse(is_sampled(self.experiment()))

    def test_one_of_the_variants_answers(self):
        variant = side_by_side_variant(self.experiment())
        self.assertEqual((variant.experiment, variant.variant), ("brevity", "brief"))
        self.assertEqual(required(variant.changes, "changes").defaultSystemRole, "Be brief.")

    def test_the_answers_are_in_a_random_order(self):
        control_first = self.pair("m1").options
        variant_first = self.pair("m2", variant_first=True).options
        self.assertEqual([option["title"] for option in control_first], list(ANSWER_TITLES))
        self.assertEqual([option[VARIANT_KEY] for option in control_first], ["a", "brief"])
        self.assertEqual([option[VARIANT_KEY] for option in variant_first], ["brief", "a"])
        self.assertEqual(variant_first[0]["content"], "Brief.")

    def test_the_thread_keeps_the_answer_that_the_person_picked(self):
        brief = self.pick(self.pair("m1", variant_first=True), [1])
        control = self.pick(self.pair("m2"), [1])
        both = self.pick(self.pair("m3"), [1, 2])
        neither = self.pick(self.pair("m4"), [])
        no_opinion = self.pick(self.pair("m6"), [], no_opinion=True)
        self.assertTrue(no_opinion.answer.no_opinion)  # type: ignore[attr-defined]
        self.assertIsNone(picked_variant(no_opinion))
        self.assertEqual(picked_variant(brief), "brief")
        self.assertEqual(picked_variant(control), "a")
        self.assertIsNone(picked_variant(both))
        self.assertIsNone(picked_variant(neither))
        self.assertIsNone(picked_variant(self.pair("m5")))
        self.assertEqual(picked_answers(self.prompt), {"m1": "Brief."})

    def test_a_pair_is_picked_once(self):
        row = self.pick(self.pair(), [2])
        with self.assertRaisesRegex(SmarterValueError, "already picked"):
            self.pick(row, [1])
        self.assertEqual(ContentChoiceAnswer.objects.filter(content_choice=row).count(), 1)

    def test_a_pick_must_fit_the_pair(self):
        row = self.pair()
        with self.assertRaisesRegex(SmarterValueError, "no option 3"):
            self.pick(row, [3])
        self.assertIsNone(side_by_side_choice(self.prompt, "another message"))

    def test_the_chat_never_sees_the_variants(self):
        row = self.pick(self.pair(), [2])
        choice = content_choice_from_model(row, waiting=False)
        self.assertTrue(choice.side_by_side)
        for option in choice.options:
            self.assertNotIn(VARIANT_KEY, option.model_dump())
        self.assertEqual(required(choice.answer, "answer").picks, [2])
