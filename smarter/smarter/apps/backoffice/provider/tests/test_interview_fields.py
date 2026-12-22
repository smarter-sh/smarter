"""
Test the typed values of an Interview's fields, from the person's words to the run's record, in a chat session.

This tests :class:`~smarter.apps.backoffice.provider.services.text_completion.lib.openai_compatible_harness.interview_fields.InterviewFieldsMixin`:
an address that the LLM sorts into its parts, a date and time read in the step's time zone, and a field's validator
tool, which may accept, refuse, replace or suggest a value. The LLM and the tools are faked: their results are the JSON
that each test sets, so the tests check what Smarter does with them, not what a model or a service writes.
"""

import json
from datetime import datetime, timedelta
from unittest import mock
from zoneinfo import ZoneInfo

from django.utils import timezone

from smarter.apps.backoffice.llmtool.plugin.base.common import SmarterPluginError
from smarter.apps.backoffice.provider.services.text_completion.lib.openai_compatible_harness import (
    OpenAICompatibleHarness,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.openai_compatible_harness import (
    completions as completions_module,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.openai_compatible_harness.interview_fields import (
    VALIDATE_CALL_ID_PREFIX,
    save_field_value,
    words_as_saved,
)
from smarter.apps.backoffice.provider.tests.test_interview_modes import (
    InterviewModesTestBase,
)
from smarter.apps.core.account.models import SmarterBudgetExceededError
from smarter.apps.frontoffice.interview.formats.addresses import (
    NOT_AN_ADDRESS_TEXT,
    InterviewAddress,
)
from smarter.apps.frontoffice.interview.modes import (
    SUGGESTIONS_KEY,
    VALIDATION_FAILED_TEXT,
    record_answers,
)
from smarter.lib.openai.messages import reply

ADDRESS = {
    "line1": "100 Main St",
    "line2": "Unit 4",
    "city": "Vancouver",
    "region": "BC",
    "postal_code": "V6B 1A1",
    "country": "ca",
}
"""The parts into which the fake LLM sorts the address.

Its country is in lower case, which Smarter capitalizes.
"""

ADDRESS_WORDS = "100 Main St, Unit 4, Vancouver BC V6B 1A1"
"""The address as the person writes it."""


def next_year() -> int:
    """The year after this one, in which every delivery time of these tests is still to come."""
    return timezone.now().year + 1


class TestInterviewFields(InterviewModesTestBase):
    """Test a booking with an address, a date and time in the future, and a date and time that may be skipped."""

    def sorted_as(self, parts: dict[str, str]):
        """A fake of the LLM, which sorts any address into these parts."""
        return mock.patch.object(
            completions_module.openai.chat.completions, "create", return_value=reply([json.dumps(parts)])
        )

    def test_a_delivery_from_its_address_to_its_record(self):
        """Test the typed values of every field, in the notes, the run, the confirmation and the submitted record."""
        self.hold("delivery.yaml")
        year = next_year()
        with self.submit():
            _, turn = self.send("Hello")
            self.assertIn(
                "Answer with a postal address, with the street, the city and the country.", self.reply_text(turn)
            )
            with self.sorted_as(ADDRESS) as create:
                _, turn = self.send(ADDRESS_WORDS, picks=[], other=ADDRESS_WORDS)
            # the LLM reads the question and the address as JSON, and the instructions tell it that both are data.
            messages = create.call_args.kwargs["messages"]
            self.assertEqual(json.loads(messages[1]["content"])["answer"], ADDRESS_WORDS)
            self.assertIn(
                "in the time zone America/Toronto",
                self.reply_text(turn),
            )
            self.assertIn("The LLM sorted the address of step address into its parts", " ".join(self.notes()))
            run = self.session_run()
            self.assertEqual(run.values["address"]["country"], "CA")
            self.assertEqual(run.values["address"]["line2"], "Unit 4")
            _, turn = self.send("tomorrow evening", picks=[], other="tomorrow evening")
            self.assertTrue(self.reply_text(turn).startswith("Please answer with a date and time"))
            _, turn = self.send("2020-01-01 10:00", picks=[], other="2020-01-01 10:00")
            self.assertTrue(
                self.reply_text(turn).startswith("Please answer with a date and time that is still to come.")
            )
            when = f"{year}-12-24 18:30"
            self.send(when, picks=[], other=when)
            _, turn = self.send("skip", picks=[], other="skip")
            self.assertIn(f"When should they arrive? {when}", self.reply_text(turn))
            self.send("Confirm", picks=[1])
        record = self.submitted[0]
        answers = {answer["step"]: answer for answer in record["answers"]}
        self.assertEqual(answers["address"]["other"], ADDRESS_WORDS)
        self.assertEqual(answers["address"]["value"], ADDRESS | {"country": "CA"})
        # The value is the moment with its offset from UTC, which Toronto's rules decide for that date.
        expected = datetime(year, 12, 24, 18, 30, tzinfo=ZoneInfo("America/Toronto"))
        self.assertEqual(answers["when"]["value"], expected.isoformat())
        self.assertIsNone(answers["card"]["value"])
        self.assertNotIn("card", self.session_run().values)

    def test_an_address_without_a_city(self):
        """Test an address that lacks a city and a country: the person is asked for both, and nothing is kept."""
        self.hold("delivery.yaml")
        with self.submit():
            self.send("Hello")
            with self.sorted_as({"line1": "100 Main St"}):
                _, turn = self.send("100 Main St", picks=[], other="100 Main St")
            text = self.reply_text(turn)
            self.assertTrue(text.startswith("Please add the city. Please add the country. Then send the whole address"))
            self.assertIn("Where should we deliver the flowers?", text)
            with self.sorted_as({}):
                _, turn = self.send("purple", picks=[], other="purple")
            self.assertTrue(self.reply_text(turn).startswith(NOT_AN_ADDRESS_TEXT))
            with mock.patch.object(completions_module.openai.chat.completions, "create", return_value=reply(["no"])):
                _, turn = self.send("somewhere", picks=[], other="somewhere")
            self.assertTrue(self.reply_text(turn).startswith(NOT_AN_ADDRESS_TEXT))
            self.assertIn("The LLM found no address in the answer to step address", " ".join(self.notes()))
        self.assertEqual(self.session_run().values, {})
        self.assertEqual(self.session_run().current_step, "address")

    def test_a_time_an_hour_away(self):
        """Test a time an hour from now, in the step's time zone, which is still to come."""
        self.hold("delivery.yaml")
        # an hour from now, on the clocks of Toronto, written as the person would write it.
        soon = timezone.now().astimezone(ZoneInfo("America/Toronto")) + timedelta(hours=1)
        words = soon.strftime("%Y-%m-%d %H:%M")
        with self.submit():
            self.send("Hello")
            with self.sorted_as(ADDRESS):
                self.send(ADDRESS_WORDS, picks=[], other=ADDRESS_WORDS)
            _, turn = self.send(words, picks=[], other=words)
        self.assertIn("When should the card say that they were sent?", self.reply_text(turn))

    def test_words_as_saved(self):
        """Test that an answer redacted by a Guardrail is read as the redacted message."""
        self.assertEqual(words_as_saved("100 Main St", "I live at 100 Main St"), "100 Main St")
        self.assertEqual(words_as_saved("100 Main St", "I live at [REDACTED]"), "I live at [REDACTED]")
        self.assertEqual(words_as_saved("", "skip"), "")

    def test_save_field_value(self):
        """Test that a value is kept, replaced, and forgotten when the field is answered again without one."""
        self.hold("delivery.yaml")
        self.send("Hello")
        run = self.session_run()
        save_field_value(run, "when", "2027-01-01T10:00:00+00:00")
        save_field_value(run, "when", "2027-01-02T10:00:00+00:00")
        self.assertEqual(self.session_run().values, {"when": "2027-01-02T10:00:00+00:00"})
        save_field_value(run, "card", None)
        save_field_value(run, "when", None)
        self.assertEqual(self.session_run().values, {})


GEOCODED = {"line1": "100 Main Street", "city": "Toronto", "region": "ON", "postal_code": "M5V 1A1", "country": "CA"}
"""The address as the fake geocoder finds it."""

OTHER_STREET = {"line1": "100 Main Avenue", "city": "Toronto", "region": "ON", "country": "CA"}
"""A second address that the fake geocoder suggests."""


def stored(parts: dict[str, str]) -> dict:
    """An address as the run keeps it: every part, with the missing ones empty."""
    return InterviewAddress(**parts).model_dump(mode="json")


class TestInterviewFieldValidators(InterviewModesTestBase):
    """Test a field's validator tool: what it says, what Smarter keeps, and the suggestions that the person picks."""

    def setUp(self):
        super().setUp()
        self.hold("validated_delivery.yaml")

    def result(self, result: dict) -> None:
        """Set what the fake validator answers."""
        self.tool_result = json.dumps(result)

    def answer_address(self):
        """Answer the address step, with the LLM's sorting faked."""
        with mock.patch.object(
            completions_module.openai.chat.completions, "create", return_value=reply([json.dumps(ADDRESS)])
        ):
            return self.send(ADDRESS_WORDS, picks=[], other=ADDRESS_WORDS)

    def test_a_valid_value_replaces_the_answers(self):
        """Test that the validator receives the answer and its value, and that its value is kept."""
        with self.submit():
            self.send("Hello")
            self.result({"status": "valid", "value": GEOCODED})
            _, turn = self.answer_address()
        self.assertIn("What is your gift code?", self.reply_text(turn))
        arguments = self.submitted[0]
        self.assertEqual((arguments["step"], arguments["answer"]), ("address", ADDRESS_WORDS))
        self.assertEqual(arguments["value"]["city"], "Vancouver")
        # the run keeps every part of the address, with the ones that the geocoder left out empty.
        self.assertEqual(self.session_run().values["address"], stored(GEOCODED))
        self.assertIn("The validator check_address of step address said: valid.", self.notes())
        # the call and its result are in the thread, as the LLM's own tool calls are.
        call_ids = [str(message.get("tool_call_id")) for message in self.thread if message.get("tool_call_id")]
        self.assertTrue(call_ids[0].startswith(VALIDATE_CALL_ID_PREFIX))

    def test_an_invalid_answer(self):
        """Test that a refused answer isn't kept, and that the person reads the reason."""
        with self.submit():
            self.send("Hello")
            self.result({"status": "invalid", "reason": "We don't deliver there."})
            _, turn = self.answer_address()
            text = self.reply_text(turn)
            self.assertTrue(text.startswith("That answer wasn't accepted: We don't deliver there."))
            self.assertIn("Where should we deliver the flowers?", text)
            self.result({"status": "invalid"})
            _, turn = self.answer_address()
        self.assertTrue(self.reply_text(turn).startswith("That answer wasn't accepted. Please check it"))
        self.assertEqual(self.session_run().values, {})
        self.assertEqual(self.session_run().current_step, "address")

    def test_picking_a_suggestion(self):
        """Test the numbered suggestions, a reply that isn't one of their numbers, and a pick."""
        with self.submit():
            self.send("Hello")
            self.result({"status": "suggestions", "suggestions": [GEOCODED, OTHER_STREET]})
            _, turn = self.answer_address()
            text = self.reply_text(turn)
            self.assertIn("Did you mean one of these? Reply with its number, or send another answer.", text)
            self.assertIn("1. 100 Main Street, Toronto, ON, M5V 1A1, CA", text)
            self.assertIn("2. 100 Main Avenue, Toronto, ON, CA", text)
            self.assertEqual(len(self.session_run().values[SUGGESTIONS_KEY]["address"]), 2)
            calls = len(self.submitted)
            # 3 is no suggestion's number: it is a new answer, which the LLM sorts and the validator checks.
            with mock.patch.object(completions_module.openai.chat.completions, "create", return_value=reply(["{}"])):
                _, turn = self.send("3", picks=[], other="3")
            self.assertTrue(self.reply_text(turn).startswith(NOT_AN_ADDRESS_TEXT))
            self.assertNotIn(SUGGESTIONS_KEY, self.session_run().values)
            self.result({"status": "suggestions", "suggestions": [GEOCODED, OTHER_STREET]})
            self.answer_address()
            calls = len(self.submitted)
            _, turn = self.send("2", picks=[], other="2")
        # the pick is saved as it is, without calling the validator again.
        self.assertEqual(len(self.submitted), calls)
        self.assertIn("What is your gift code?", self.reply_text(turn))
        values = self.session_run().values
        self.assertEqual(values["address"], stored(OTHER_STREET))
        self.assertNotIn(SUGGESTIONS_KEY, values)
        self.assertIn("The person picked suggestion 2 of step address's validator.", self.notes())
        # the answer's words are the suggestion as the person read it, which the record keeps beside its value.
        answers = {answer.step: answer for answer in record_answers(self.session_run())}
        self.assertEqual(answers["address"].other, "100 Main Avenue, Toronto, ON, CA")
        self.assertEqual(answers["address"].value_text(), "100 Main Avenue, Toronto, ON, CA")

    def test_a_text_fields_value(self):
        """Test that a text field's validator may give a value, e.g. a code as the shop writes it."""
        with self.submit():
            self.send("Hello")
            self.result({"status": "valid"})
            self.answer_address()
            self.result({"status": "valid", "value": " GIFT-1234 "})
            _, turn = self.send("gift 1234", picks=[], other="gift 1234")
        self.assertEqual(self.session_run().values["code"], "GIFT-1234")
        self.assertEqual(self.session_run().status, "finished")

    def test_failures(self):
        """Test that the person is asked again when the tool is missing, blocked, or answers what Smarter can't read."""
        with self.submit():
            self.send("Hello")
            for result in ("not json", '["a list"]', '{"status": "maybe"}', '{"status": "valid", "value": 7}'):
                self.tool_result = result
                with self.subTest(result=result):
                    _, turn = self.answer_address()
                    self.assertTrue(self.reply_text(turn).startswith(VALIDATION_FAILED_TEXT))
            self.function_name = None
            with self.assertLogs(level="WARNING"):
                _, turn = self.answer_address()
            self.assertTrue(self.reply_text(turn).startswith(VALIDATION_FAILED_TEXT))
            self.assertIn(
                "The validator check_address of step address failed: the LLMClient has no tool named check_address. "
                "Smarter asks the step again.",
                self.notes(),
            )
        self.function_name = "smarter_plugin_0000000001"
        with self.submit(), mock.patch.object(OpenAICompatibleHarness, "screen_tool_call", return_value=None):
            _, turn = self.answer_address()
        self.assertTrue(self.reply_text(turn).startswith(VALIDATION_FAILED_TEXT))
        self.assertEqual(self.session_run().values, {})

    def test_a_call_is_charged_no_tokens(self):
        """Test that a validator's call is charged no tokens, since no response of the LLM made it."""
        with self.submit():
            self.send("Hello")
            self.result({"status": "valid"})
            self.answer_address()
        # without a response of the LLM, the counts would be None, which a charge refuses.
        self.assertEqual(self.charged_tokens, [(0, 0, 0)])

    def test_a_tool_that_raises(self):
        """Test that a validator that raises fails the validation, answers its call in the thread, and logs no answer."""
        with self.submit():
            self.send("Hello")
            with (
                mock.patch.object(
                    OpenAICompatibleHarness, "process_tool_call", side_effect=SmarterPluginError("bad arguments")
                ),
                self.assertLogs(level="WARNING") as logs,
            ):
                _, turn = self.answer_address()
        self.assertTrue(self.reply_text(turn).startswith(VALIDATION_FAILED_TEXT))
        self.assertNotIn("Main St", " ".join(logs.output))
        self.assertIn("SmarterPluginError", " ".join(logs.output))
        results = [message for message in self.thread if message.get("role") == "tool"]
        self.assertEqual(results[-1].get("content"), "The tool failed: SmarterPluginError.")
        self.assertEqual(self.session_run().values, {})

    def test_a_used_up_budget_stops_the_prompt(self):
        """Test that a budget that a validator's call used up stops the prompt, as it does for the LLM's own calls."""
        with self.submit():
            self.send("Hello")
            with mock.patch.object(
                OpenAICompatibleHarness, "process_tool_call", side_effect=SmarterBudgetExceededError("Used up.")
            ):
                self.assertRaises(SmarterBudgetExceededError, self.answer_address)
