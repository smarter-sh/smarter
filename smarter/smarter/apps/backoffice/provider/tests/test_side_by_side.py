"""
Test that the harness pairs a sample of the LLM's answers with a variant's, for a side-by-side A/B test.

See :mod:`smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.side_by_side`.
"""

import secrets
from typing import Optional
from unittest.mock import MagicMock, patch

import openai
from openai.types.chat import ChatCompletion
from pydantic import SecretStr

from smarter.apps.backoffice.prompt.content_choices import VARIANT_KEY
from smarter.apps.backoffice.prompt.contract.models import (
    PromptChatApiContentChoiceAnswer,
)
from smarter.apps.backoffice.prompt.experiments import save_pick
from smarter.apps.backoffice.prompt.models import ContentChoice, Prompt
from smarter.apps.backoffice.prompt.signals import side_by_side_offered
from smarter.apps.backoffice.prompt.tests.base_classes import TestPromptQueuedTasksMixin
from smarter.apps.backoffice.provider.models import Provider
from smarter.apps.backoffice.provider.services.text_completion.lib.harness import (
    SmarterHarness,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.api import (
    OPENAI_CHAT_COMPLETIONS,
    provider_api_for,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.internal_keys import (
    _InternalKeys,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    SmarterThreadMessage,
    content_of,
    identified,
    message_id_of,
)
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.openai.messages import assistant_message, system_message, user_message
from smarter.lib.typing import SmarterDictType, required

MODULE = "smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.side_by_side"

SIDE_BY_SIDE: SmarterDictType = {
    "name": "brevity",
    "mode": "sideBySide",
    "sideBySide": {"percent": 100},
    "variants": [
        {
            "name": "brief",
            "prompt": {"defaultModel": "gpt-4o", "defaultSystemRole": "Be brief.", "defaultTemperature": 0.0},
        }
    ],
}

CONTROL_ANSWER = "Python is a programming language that is easy to read, with a large standard library."
VARIANT_ANSWER = "A readable programming language."


def completion(content: str, model: str = "gpt-6-luna", finish_reason: str = "stop") -> ChatCompletion:
    """An LLM's answer."""
    response = ChatCompletion.model_validate(
        {
            "id": "chatcmpl-1",
            "object": "chat.completion",
            "created": 0,
            "model": model,
            "choices": [
                {"index": 0, "finish_reason": finish_reason, "message": {"role": "assistant", "content": content}}
            ],
            "usage": {"prompt_tokens": 20, "completion_tokens": 5, "total_tokens": 25},
        }
    )
    return response


class TestSideBySide(TestAccountMixin, TestPromptQueuedTasksMixin):
    """Test the pair of answers that the harness offers, and the answer that the thread keeps."""

    def setUp(self):
        super().setUp()
        self.provider_orm = Provider.objects.filter(name="openai").first()
        if self.provider_orm is None:
            self.skipTest("the platform's openai Provider does not exist.")
        self.llmclient = LLMClient.objects.create(
            name=f"test_side_by_side_{self.hash_suffix}",
            user_profile=self.user_profile,
            provider="openai",
            default_model="gpt-6-luna",
            default_system_role="You explain programming.",
            default_temperature=0.5,
            default_max_tokens=1000,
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
        self.answer = identified(assistant_message(CONTROL_ANSWER))
        self.harness = self.answered_harness()
        self.charges: list[tuple[list[str], int]] = []

    def answered_harness(self) -> SmarterHarness:
        """A harness whose prompt the control answered at once."""
        harness = SmarterHarness(
            provider=self.provider_orm,
            provider_name="openai",
            base_url="https://api.example.com/v1/",
            api_key=SecretStr("sk-test"),
            default_model="gpt-6-luna",
        )
        harness.prompt = self.prompt
        harness.data = {"messages": [user_message("What is Python?")]}
        with (
            patch.object(SmarterHarness, "validate"),
            patch.object(SmarterHarness, "authorize_budgets"),
        ):
            harness.prepare_settings()
        thread: list[SmarterThreadMessage] = [
            system_message("You explain programming."),
            user_message("What is Python?"),
            self.answer,
        ]
        harness.messages = thread
        harness.iteration = 1
        harness.first_response = completion(CONTROL_ANSWER)
        harness.confirmation = None
        harness.content_choice = None
        harness.side_by_side = None
        return harness

    def charge(self, locators: list[str], charge_type: str, charge_user: bool = True) -> None:
        """Record a charge, and the tokens that it charges."""
        self.charges.append((locators, required(self.harness.total_tokens, "total_tokens")))

    def offer(self, variant: Optional[ChatCompletion] = None, sampled: bool = True) -> MagicMock:
        """Offer the pair, with the variant's answer.

        Returns the stand-in of the request to the LLM. The stand-in of the side_by_side_offered signal's send is
        ``self.offered``.
        """
        if variant is None:
            variant = completion(VARIANT_ANSWER, model="gpt-4o")
        with (
            patch(f"{MODULE}.is_sampled", return_value=sampled),
            patch.object(SmarterHarness, "create_completion", return_value=variant) as create,
            patch.object(SmarterHarness, "_create_charge_by_type", side_effect=self.charge),
            patch.object(side_by_side_offered, "send") as offered,
        ):
            self.harness.offer_side_by_side()
        self.offered = offered
        return create

    def pair(self) -> Optional[ContentChoice]:
        """The pair that the session's answer shows, once the queued save has run, as the worker would."""
        self.save_content_choices()
        return ContentChoice.objects.filter(prompt=self.prompt).exclude(experiment="").first()

    def test_a_sampled_answer_is_paired_with_a_variants(self):
        self.harness.total_tokens = 7
        create = self.offer()
        kwargs = create.call_args.args[0]
        self.assertEqual(kwargs[_InternalKeys.MODEL_KEY], "gpt-4o")
        self.assertEqual(kwargs[_InternalKeys.TEMPERATURE_KEY], 0.0)
        self.assertNotIn(_InternalKeys.TOOLS_KEY, kwargs)
        messages = kwargs[_InternalKeys.MESSAGES_KEY]
        # the variant answers the thread without the control's answer, with its own system prompt.
        self.assertEqual([message[OpenAIMessageKeys.MESSAGE_ROLE_KEY] for message in messages], ["system", "user"])
        self.assertEqual(messages[0][OpenAIMessageKeys.MESSAGE_CONTENT_KEY], "Be brief.")
        # the harness's settings and tokens are the control's again.
        self.assertEqual((self.harness.model, self.harness.total_tokens), ("gpt-6-luna", 7))
        self.assertEqual(
            self.charges,
            [([required(self.provider_orm, "provider").record_locator, self.llmclient.record_locator], 25)],
        )

        row = required(self.pair(), "pair")
        self.assertEqual((row.message_id, row.experiment, row.kind), (message_id_of(self.answer), "brevity", "pair"))
        answers = {option[VARIANT_KEY]: option["content"] for option in row.options}
        self.assertEqual(answers, {"a": CONTROL_ANSWER, "brief": VARIANT_ANSWER})
        choice = required(self.harness.content_choice, "content_choice")
        self.assertTrue(choice.side_by_side)
        self.assertEqual(choice.smarter_message_id, row.message_id)
        self.assertEqual({option.content for option in choice.options}, {CONTROL_ANSWER, VARIANT_ANSWER})
        self.assertNotIn(VARIANT_KEY, choice.options[0].model_dump())
        variant = required(self.harness.side_by_side, "side_by_side")
        self.assertEqual(
            variant.model_dump(), {"experiment": "brevity", "variant": "brief", "model": "gpt-4o", "temperature": 0.0}
        )
        self.offered.assert_called_once_with(
            sender=self.harness.offer_side_by_side,
            prompt=self.prompt,
            experiment="brevity",
            variant="brief",
            model="gpt-4o",
        )

    def test_the_journal_records_the_variant(self):
        self.offer()
        self.harness.first_iteration = {
            _InternalKeys.REQUEST_KEY: {},
            _InternalKeys.RESPONSE_KEY: completion(CONTROL_ANSWER).model_dump(mode="json"),
        }
        self.harness.second_iteration = {}
        self.harness.request_meta_data = {}
        self.harness.serialized_tool_calls = []
        smarter = self.harness.handle_completion()[_InternalKeys.SMARTER_RESPONSE_KEY]
        self.assertEqual(smarter[_InternalKeys.SMARTER_EXPERIMENT_KEY]["variant"], "brief")
        self.assertTrue(smarter[_InternalKeys.SMARTER_CONTENT_CHOICE_KEY]["side_by_side"])

    def test_an_answer_that_is_not_sampled(self):
        create = self.offer(sampled=False)
        create.assert_not_called()
        self.offered.assert_not_called()
        self.assertIsNone(self.pair())
        self.assertIsNone(self.harness.content_choice)

    def test_an_llmclient_without_feedback_has_no_pairs(self):
        LLMClient.objects.filter(pk=self.llmclient.pk).update(feedback_buttons=False)
        self.prompt.llmclient.refresh_from_db()
        self.offer().assert_not_called()
        self.assertIsNone(self.pair())

    def test_a_prompt_that_waits_for_a_confirmation(self):
        self.harness.confirmation = MagicMock()
        self.offer().assert_not_called()
        self.assertIsNone(self.pair())

    def test_an_answer_that_calls_tools_or_was_blocked(self):
        self.harness.first_response = completion("", finish_reason="tool_calls")
        self.offer().assert_not_called()
        self.harness.first_response = completion("Blocked.", finish_reason="content_filter")
        self.offer().assert_not_called()
        self.assertIsNone(self.pair())

    def test_a_variant_that_fails_leaves_the_control_alone(self):
        with (
            patch(f"{MODULE}.is_sampled", return_value=True),
            patch.object(SmarterHarness, "create_completion", side_effect=openai.OpenAIError("down")),
            self.assertLogs(MODULE, level="WARNING") as logs,
        ):
            self.harness.offer_side_by_side()
        self.assertIn("the provider answered 500", logs.output[0])
        self.assertIsNone(self.pair())
        self.assertIsNone(self.harness.content_choice)

    def test_a_variants_answer_that_a_guardrail_blocks(self):
        blocked = completion("That answer was blocked.", finish_reason="content_filter")
        with patch.object(SmarterHarness, "handle_output_guardrails", return_value=blocked):
            self.offer()
        self.assertIsNone(self.pair())

    def test_a_variant_with_another_provider(self):
        other = MagicMock(
            api=OPENAI_CHAT_COMPLETIONS,
            base_url="https://other.example.com/v1/",
            default_model="other-model",
            record_locator="other",
        )
        other.api_key.get_secret.return_value = "sk-other"
        experiment = {**SIDE_BY_SIDE, "variants": [{"name": "other", "prompt": {"provider": "other"}}]}
        LLMClient.objects.filter(pk=self.llmclient.pk).update(experiment=experiment)
        self.prompt.llmclient.refresh_from_db()
        lookup = "smarter.apps.backoffice.provider.services.text_completion.providers.smarter_compatible_client"
        with (
            patch(f"{lookup}.get_client_orm_by_provider_name_and_user", return_value=other),
            patch(f"{MODULE}.provider_api_for", wraps=provider_api_for) as api_for,
        ):
            create = self.offer()
        self.assertEqual(create.call_args.args[0][_InternalKeys.MODEL_KEY], "other-model")
        # the variant's request goes through its own Provider's api, and the control's api is left as it was.
        api_for.assert_called_once_with(other)
        variant_api = create.call_args.kwargs["provider_api"]
        self.assertEqual(variant_api.base_url, "https://other.example.com/v1/")
        self.assertEqual(variant_api.api_key, "sk-other")
        self.assertEqual(self.harness.provider_api.base_url, "https://api.example.com/v1/")
        self.assertEqual(self.charges[0][0][0], "other")
        self.assertEqual(required(self.pair(), "pair").experiment, "brevity")

    def test_the_thread_keeps_the_answer_that_the_person_picked(self):
        self.offer()
        row = required(self.pair(), "pair")
        thread = [user_message("What is Python?"), self.answer]
        self.assertEqual(self.harness.with_picked_answers(thread), thread)
        number = [option[VARIANT_KEY] for option in row.options].index("brief") + 1
        save_pick(row, PromptChatApiContentChoiceAnswer(smarter_message_id=row.message_id, picks=[number]))
        self.save_content_choices()
        kept = self.harness.with_picked_answers(thread)
        self.assertEqual(content_of(kept[1]), VARIANT_ANSWER)
        self.assertEqual(message_id_of(kept[1]), message_id_of(self.answer))
        self.assertEqual(self.harness.with_picked_answers([]), [])
