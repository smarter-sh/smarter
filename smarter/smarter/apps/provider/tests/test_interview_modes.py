"""
Test an Interview of each mode besides survey and quiz, from its first message to its record, in a chat session.

This tests :class:`~smarter.apps.provider.services.text_completion.lib.openai_compatible_harness.interview_modes.InterviewModesMixin`
and the parts of :mod:`smarter.apps.interview.modes` that read a run's answers. The submit tool's call is faked where
it would run the tool: its result is what each test sets.
"""

import json
from typing import Optional
from unittest import mock

from openai.types.chat import ChatCompletionMessageToolCall

from smarter.apps.catalog.models import Catalog
from smarter.apps.catalog.tests.helpers import catalog_of
from smarter.apps.interview.engine import step_named
from smarter.apps.interview.llm.cart import ADD_LINE, CHECKOUT, TOOLS, CartToolkit
from smarter.apps.interview.models import Interview
from smarter.apps.interview.modes import run_record
from smarter.apps.llmclient.models import LLMClient
from smarter.apps.prompt.contract.models import PromptChatApiInterviewProgress
from smarter.apps.prompt.models import ContentChoice
from smarter.apps.provider.services.text_completion.lib.openai_compatible_harness import (
    OpenAICompatibleHarness,
)
from smarter.apps.provider.services.text_completion.lib.openai_compatible_harness.interview_modes import (
    ALREADY_VOTED_TEXT,
    SIGN_IN_TO_ATTEST_TEXT,
    SUBMIT_CALL_ID,
)
from smarter.apps.provider.services.text_completion.lib.openai_compatible_harness.interviews import (
    InterviewTurn,
)
from smarter.apps.provider.services.text_completion.lib.thread import (
    tool_result_message,
)
from smarter.apps.provider.tests.test_interviews_prompt import InterviewPromptTestBase
from smarter.common.exceptions import SmarterValueError
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.typing import SmarterDictType, required

LARGE_MARGHERITAS = {
    "itemId": "margherita",
    "quantity": 2,
    "modifiers": [{"group": "size", "options": ["large"]}, {"group": "toppings", "options": ["mushrooms"]}],
}
"""The arguments with which the LLM adds two large margheritas with mushrooms, at 16.75 each, to the cart."""

SUBMIT_FUNCTION = "smarter_plugin_0000000001"
"""The function name that the fake submit tool is called by."""


def provider_progress(provider: OpenAICompatibleHarness) -> PromptChatApiInterviewProgress:
    """The progress that a prompt's response carries."""
    return required(provider.interview_progress, "progress")


class InterviewModesTestBase(InterviewPromptTestBase):
    """A chat session whose LLMClient holds an Interview of a test manifest, with a fake submit tool."""

    def setUp(self):
        super().setUp()
        self.tool_result = '{"status": "ok"}'
        self.submitted: list[SmarterDictType] = []
        self.function_name: Optional[str] = SUBMIT_FUNCTION
        self.last_provider: Optional[OpenAICompatibleHarness] = None

    def hold(self, filename: str) -> Interview:
        """Hold the Interview of a test manifest instead of the survey."""
        interview = self.saved(filename)
        self.llmclient.interview = interview
        self.llmclient.save()
        # the LLMClient lets go of the Interview before its cleanup deletes it, which the LLMClient would protect.
        self.addCleanup(LLMClient.objects.filter(pk=self.llmclient.pk).update, interview=self.survey)
        return interview

    def run_tool(self, harness: OpenAICompatibleHarness, tool_call: ChatCompletionMessageToolCall) -> None:
        """A fake of process_tool_call(), which answers the call with the test's result."""
        self.submitted.append(json.loads(tool_call.function.arguments))
        harness.append_message(tool_result_message(self.tool_result, tool_call.id, tool_call.function.name))

    def submit(self):
        """Fake the submit tool, which the LLMClient offers as SUBMIT_FUNCTION."""
        test = self
        patches = mock.patch.multiple(
            OpenAICompatibleHarness,
            submit_function=mock.Mock(side_effect=lambda *_: test.function_name),
            process_tool_call=lambda harness, tool_call: test.run_tool(harness, tool_call),
            screen_tool_call=lambda harness, tool_call: tool_call,
        )
        return patches

    def generated(self):
        """Fake the LLM that fills in a step: it shows the step's own options."""
        return mock.patch.object(OpenAICompatibleHarness, "generate_step", side_effect=lambda step: (step, [], ""))

    def last_row(self) -> ContentChoice:
        """The question that waits."""
        return required(ContentChoice.objects.filter(prompt=self.prompt).order_by("-id").first(), "row")


class TestInterviewModes(InterviewModesTestBase):
    """Test an order, a booking, an application, a triage, an attestation, a poll and a checklist."""

    def test_an_order(self):
        """Test an order from its items to its confirmation, a change of mind, and its submission."""
        self.hold("order.yaml")
        with self.submit():
            _, turn = self.send("Hello")
            self.assertEqual(self.reply_text(turn), "Which pizzas would you like?")
            items = self.last_row()
            self.assertEqual((items.min_picks, items.max_picks), (0, 11))
            self.assertEqual(
                items.options[0],
                {"title": "Margherita", "content": "", "price": 12.5, "currency": "EUR", "max_quantity": 5},
            )
            with self.assertRaisesRegex(SmarterValueError, "more than 5 times"):
                self.send("6 Margheritas", picks=[1] * 6)
            _, turn = self.send("Margherita, Margherita, Garlic bread", picks=[1, 1, 3])
            self.assertEqual(self.reply_text(turn), "Where should we deliver it?")
            _, turn = self.send("1 Main St", picks=[], other="1 Main St")
            text = self.reply_text(turn)
            self.assertIn("- 2 × Margherita: 25.00 EUR\n- 1 × Garlic bread: 4.00 EUR\n\nTotal: 29.00 EUR", text)
            self.assertEqual(self.last_row().step, "smarter_confirm")
            # Change goes back to the first step, and the new answers replace the old ones.
            _, turn = self.send("Change", picks=[2])
            self.assertEqual(self.reply_text(turn), "Which pizzas would you like?")
            self.send("Pepperoni", picks=[2])
            _, turn = self.send("2 Main St", picks=[], other="2 Main St")
            self.assertIn("Total: 14.00 EUR", self.reply_text(turn))
            self.assertEqual(self.submitted, [])
            self.tool_result = '{"status": "ok", "message": "Your order of 14.00 EUR arrives at 7."}'
            self.last_provider, turn = self.send("Confirm", picks=[1])
        text = self.reply_text(turn)
        self.assertTrue(text.startswith("Thank you."))
        self.assertIn("Total: 14.00 EUR", text)
        self.assertIn("Your order of 14.00 EUR arrives at 7.", text)
        record = self.submitted[0]
        self.assertEqual(
            record["order"],
            {
                "currency": "EUR",
                "catalog": "",
                "lines": [
                    {
                        "item": "Pepperoni",
                        "quantity": 1,
                        "price": "14.0",
                        "total": "14.0",
                        "item_id": "",
                        "modifiers": [],
                        "removals": [],
                        "note": "",
                    }
                ],
                "total": "14.0",
            },
        )
        self.assertEqual([answer["other"] for answer in record["answers"]], ["", "2 Main St"])
        self.assertNotIn("submission", record)
        run = self.session_run()
        self.assertEqual(run.status, "finished")
        self.assertIsNotNone(run.submitted_at)
        # the confirmations aren't steps of the manifest, so the progress counts the 2 steps that were answered.
        self.assertEqual(provider_progress(required(self.last_provider, "provider")).answered, 2)
        self.assertIn("Smarter started the Interview pizza_order_", self.notes()[0])
        self.assertIn(", an order: attempt 1.", self.notes()[0])
        result = required(run.result, "result")
        self.assertEqual(result["submission"]["status"], "accepted")
        # the call and its result are in the thread, as the LLM's own tool calls are.
        call_ids = [message.get("tool_call_id") for message in self.thread]
        self.assertIn(SUBMIT_CALL_ID, call_ids)

    def hold_cart_order(self) -> Catalog:
        """Hold the order whose items come from a Catalog, the Catalog app's test menu, in CAD."""
        catalog = catalog_of(f"test_cart_order_{self.hash_suffix}")
        catalog.user_profile = self.user_profile
        catalog.save()
        # registered before the Interview's cleanup, so it runs after it: the Interview protects the Catalog.
        self.addCleanup(Catalog.objects.filter(pk=catalog.pk).delete)
        interview = self.hold("cart_order.yaml")
        interview.catalog = catalog
        interview.save()
        return catalog

    def after_calls(self, provider: OpenAICompatibleHarness) -> Optional[InterviewTurn]:
        """After a round of the LLM's tool calls, let the harness end the cart step, as run_tool_rounds() does."""
        turn: Optional[InterviewTurn] = None
        try:
            provider.after_cart_calls()
        except InterviewTurn as raised:
            turn = raised
            provider.append_openai_response(raised.response)
            provider.record_interview_step()
        self.thread = list(required(provider.messages, "messages"))
        return turn

    def test_an_order_from_a_catalog(self):
        """Test an order whose cart the LLM fills and checks out with its tools, from the cart to its submission."""
        catalog = self.hold_cart_order()
        with self.submit():
            _, turn = self.send("Hello")
            self.assertEqual(self.reply_text(turn), "What would you like to order?")
            self.assertEqual([option["title"] for option in self.last_row().options], ["Check out"])
            # the LLM is told how to take the order when the cart step starts, with the step's own instructions.
            system_texts = []
            for message in self.thread:
                if message.get(OpenAIMessageKeys.MESSAGE_ROLE_KEY) == OpenAIMessageKeys.SYSTEM_MESSAGE_KEY:
                    system_texts.append(str(message.get(OpenAIMessageKeys.MESSAGE_CONTENT_KEY)))
            cart_texts = [text for text in system_texts if text.endswith("Suggest a cola with every pizza.")]
            self.assertEqual(len(cart_texts), 1, system_texts)

            # the person's words are for the LLM, which gets the cart's tools.
            provider, turn = self.send("Two large margheritas with mushrooms, and a cola")
            self.assertIsNone(turn)
            toolkit = required(provider.cart_toolkit, "cart_toolkit")
            self.assertEqual(toolkit.catalog, catalog)
            self.assertIn("The LLM takes the order of step cart, with the cart tools.", self.notes())
            toolkit.call(ADD_LINE, json.dumps(LARGE_MARGHERITAS))
            toolkit.call(ADD_LINE, '{"itemId": "cola"}')
            self.assertIsNone(self.after_calls(provider))
            cart = required(provider_progress(provider).cart, "cart")
            self.assertEqual((cart.currency, cart.subtotal, len(cart.lines)), ("CAD", "35.50", 2))

            # the LLM checks the cart out, which answers the step.
            provider, _ = self.send("That's all.")
            required(provider.cart_toolkit, "cart_toolkit").call(CHECKOUT)
            turn = self.after_calls(provider)
            self.assertEqual(self.reply_text(turn), "Where should we deliver it?")
            self.assertIsNone(provider.cart_toolkit)
            _, turn = self.send("1 Main St", picks=[], other="1 Main St")
            text = self.reply_text(turn)
            self.assertIn("- 2 × Margherita (Size: Large; Extra toppings: Mushrooms): 33.50 CAD", text)
            self.assertIn("- 1 × Cola: 2.00 CAD\n\nTotal: 35.50 CAD", text)
            self.send("Confirm", picks=[1])
        order = self.submitted[0]["order"]
        self.assertEqual((order["currency"], order["catalog"], order["total"]), ("CAD", catalog.name, "35.50"))
        first = order["lines"][0]
        self.assertEqual(
            (first["item_id"], first["quantity"], first["price"], first["total"]), ("margherita", 2, "16.75", "33.50")
        )
        self.assertEqual(first["modifiers"][0]["options"], ["large"])
        self.assertEqual(self.session_run().status, "finished")

    def test_a_cart_checked_out_by_its_button(self):
        """Test the Check out button: refused while the cart is empty, and then it answers the step."""
        self.hold_cart_order()
        self.send("Hello")
        _, turn = self.send("Check out", picks=[1])
        self.assertIn("The cart is empty: add something to it first.", self.reply_text(turn))
        provider, _ = self.send("A cola, please")
        required(provider.cart_toolkit, "cart_toolkit").call(ADD_LINE, '{"itemId": "cola"}')
        _, turn = self.send("Check out", picks=[1])
        self.assertEqual(self.reply_text(turn), "Where should we deliver it?")

    def test_the_cart_tools(self):
        """Test that the harness offers the cart's tools, and runs their calls as tools that Smarter answers itself."""
        catalog = self.hold_cart_order()
        self.send("Hello")
        provider, _ = self.send("What pizzas do you have?")
        provider.tools = None
        provider.available_functions = {}
        provider.handle_cart()
        tools: list[SmarterDictType] = required(provider.tools, "tools")
        names = []
        for tool in tools:
            names.append(tool["function"]["name"])
        self.assertEqual(names, list(TOOLS))
        self.assertEqual(sorted(provider.available_functions), sorted(TOOLS))
        self.assertTrue(provider.is_smarter_tool(CHECKOUT))
        self.assertFalse(provider.is_smarter_tool("get_weather"))
        locators: list[str] = []
        result = provider.call_smarter_tool(ADD_LINE, {"itemId": "cola"}, {}, locators)
        self.assertEqual(required(result, "result")["status"], "ok")  # type: ignore[index]
        # the call is charged to the Catalog, so that its usage reports count what its carts took.
        self.assertEqual(locators, [catalog.record_locator])
        # without a cart step that waits, the harness offers no cart tools, and has nothing to do after a round.
        provider.cart_toolkit = None
        provider.tools = None
        provider.handle_cart()
        self.assertIsNone(provider.tools)
        self.assertIsNone(self.after_calls(provider))
        self.assertIsInstance(CartToolkit(self.session_run()), CartToolkit)

    def test_an_order_in_words(self):
        """Test an order in a chat that doesn't show the questions' buttons."""
        self.hold("order.yaml")
        _, turn = self.send("Hello", shown=False)
        self.assertIn(
            "1. Margherita: 12.50 EUR (up to 5)\n2. Pepperoni: 14.00 EUR (up to 5)\n3. Garlic bread: 4.00 EUR",
            self.reply_text(turn),
        )
        _, turn = self.send("1, 1 2", shown=False)
        self.assertEqual(self.reply_text(turn), "Where should we deliver it?")
        first = required(ContentChoice.objects.filter(prompt=self.prompt).order_by("id").first(), "first")
        answer = self.answer_of(first)
        self.assertEqual(answer.picks, [1, 1, 2])

    def test_a_booking_offers_fresh_times(self):
        """Test a booking whose submit tool refuses the time: the LLM fills in its step again."""
        self.hold("booking.yaml")
        with self.submit(), self.generated():
            self.send("Hello")
            _, turn = self.send("Monday at 10", picks=[1])
            self.assertIn("Answer with an email address.", self.reply_text(turn))
            _, turn = self.send("ada", picks=[], other="ada")
            self.assertTrue(self.reply_text(turn).startswith("Please answer with an email address"))
            _, turn = self.send("ada@example.com", picks=[], other="ada@example.com")
            self.assertIn("- When would you like to meet? Monday at 10", self.reply_text(turn))
            self.tool_result = '{"status": "rejected", "reason": "Monday at 10 is taken."}'
            _, turn = self.send("Confirm", picks=[1])
            self.assertIn("That didn't work: Monday at 10 is taken. Please choose again.", self.reply_text(turn))
            self.assertIn("When would you like to meet?", self.reply_text(turn))
            self.assertEqual(self.session_run().status, "in_progress")
            self.tool_result = '{"status": "ok", "message": "See you on Tuesday."}'
            self.send("Tuesday at 14", picks=[2])
            self.send("ada@example.com", picks=[], other="ada@example.com")
            _, turn = self.send("Confirm", picks=[1])
        self.assertIn("See you on Tuesday.", self.reply_text(turn))
        self.assertEqual(
            [record["answers"][0]["picks"] for record in self.submitted], [["Monday at 10"], ["Tuesday at 14"]]
        )
        self.assertEqual(self.session_run().status, "finished")

    def test_an_application(self):
        """Test an application's fields, which are checked, and one that is skipped."""
        self.hold("application.yaml")
        answers = ["ada@example.com", "15", "36", "2027-01-04", "skip", "+44 20 7946 0000", "ABC-123"]
        with self.submit():
            self.send("Hello", shown=False)
            replies = []
            for text in answers:
                _, turn = self.send(text, shown=False)
                replies.append(self.reply_text(turn))
        self.assertTrue(replies[1].startswith("Please answer with a number of at least 16."))
        self.assertIn("Say skip to skip it.", replies[3])
        values = [answer["other"] for answer in self.submitted[0]["answers"]]
        self.assertEqual(values, ["ada@example.com", "36", "2027-01-04", "skip", "+44 20 7946 0000", "ABC-123"])
        self.assertEqual(self.submitted[0]["mode"], "application")

    def test_a_triage(self):
        """Test that an outcome answers the person, ends the run, and routes its record."""
        self.hold("triage.yaml")
        with self.submit():
            self.send("Hello")
            provider, turn = self.send("A bill", picks=[1])
        self.assertEqual(self.reply_text(turn), "Our billing team will write to you within a day.\n\nThank you.")
        self.assertIsNone(provider.content_choice)
        self.assertEqual((self.submitted[0]["outcome"], self.submitted[0]["route"]), ("billing", "billing"))
        self.assertEqual(ContentChoice.objects.filter(prompt=self.prompt).count(), 1)
        self.assertEqual(self.session_run().status, "finished")

    def test_an_attestation(self):
        """Test that an attestation needs a signed-in person, who signs it with their full name."""
        self.hold("attestation.yaml")
        _, turn = self.send("Hello")
        self.assertEqual(self.reply_text(turn), SIGN_IN_TO_ATTEST_TEXT)
        self.assertFalse(ContentChoice.objects.filter(prompt=self.prompt).exists())
        self.prompt = self.new_prompt(end_user="u_ada")
        self.thread = []
        _, turn = self.send("Hello")
        self.assertIn("To agree, type your full name.", self.reply_text(turn))
        _, turn = self.send("A", picks=[], other="A")
        self.assertTrue(self.reply_text(turn).startswith("To agree, please type your full name."))
        _, turn = self.send("Ada Lovelace", picks=[], other="Ada Lovelace")
        self.assertIn("Signed by Ada Lovelace.", self.reply_text(turn))
        result = required(self.session_run().result, "result")
        signature = result["signature"]
        self.assertEqual((signature["name"], signature["version"]), ("Ada Lovelace", "1.0.0"))
        self.assertEqual(signature["statement"], "I have read the code of conduct, and I will follow it.")
        self.assertEqual((result["user"], result["submission"]), ("u_ada", None))

    def test_a_poll(self):
        """Test a poll's totals after each vote, and one vote for each signed-in person."""
        poll = self.hold("poll.yaml")
        self.prompt = self.new_prompt(end_user="u_ada")
        self.send("Hello")
        _, turn = self.send("Go", picks=[2])
        self.assertIn("- Rust: 0 votes\n- Go: 1 vote\n- Kotlin: 0 votes", self.reply_text(turn))
        self.assertIn("Thank you for voting.", self.reply_text(turn))
        # the same person, in another chat session, has voted.
        self.prompt = self.new_prompt(end_user="u_ada")
        self.thread = []
        _, turn = self.send("Hello")
        self.assertEqual(self.reply_text(turn), ALREADY_VOTED_TEXT)
        # an anonymous person votes once in each session, and an anonymous poll's record has no user.
        poll.poll = {"showResults": "atEnd", "anonymous": True}
        poll.save()
        self.prompt = self.new_prompt()
        self.thread = []
        self.send("Hello")
        _, turn = self.send("Go", picks=[2])
        self.assertTrue(self.reply_text(turn).startswith("Thank you for voting.\n\nVotes so far"))
        self.assertIn("- Go: 2 votes", self.reply_text(turn))
        self.assertEqual(required(self.session_run().result, "result")["user"], "")

    def test_a_checklist(self):
        """Test checks, the note that a failure needs, and the report of the failures."""
        self.hold("checklist.yaml")
        with self.submit():
            _, turn = self.send("Hello", shown=False)
            self.assertIn("1. Pass\n2. Fail\n3. Doesn't apply", self.reply_text(turn))
            _, turn = self.send("fail", shown=False)
            self.assertTrue(self.reply_text(turn).startswith("Please say what is wrong."))
            _, turn = self.send("fail: boxes block the door", shown=False)
            self.assertIn("The extinguisher is charged.", self.reply_text(turn))
            _, turn = self.send("Pass", picks=[1])
        text = self.reply_text(turn)
        self.assertIn("These checks failed:\n\n- The fire exits are clear. boxes block the door", text)
        failures = self.submitted[0]["failures"]
        self.assertEqual(
            failures, [{"step": "exits", "check": "The fire exits are clear.", "note": "boxes block the door"}]
        )

    def test_a_check_that_picks_two_results(self):
        """Test that a check takes one result."""
        self.hold("checklist.yaml")
        self.send("Hello")
        _, turn = self.send("Pass, Fail", picks=[1, 2])
        self.assertTrue(self.reply_text(turn).startswith("Please pick one"))

    def test_a_submit_tool_that_is_missing(self):
        """Test a run whose submit tool the LLMClient doesn't have."""
        self.hold("triage.yaml")
        self.function_name = None
        with self.submit():
            self.send("Hello")
            _, turn = self.send("A course", picks=[2])
        self.assertIn(
            "It wasn't accepted: Smarter couldn't send it: the LLMClient has no tool named open_ticket.",
            self.reply_text(turn),
        )
        self.assertEqual(self.submitted, [])
        self.assertIsNone(self.session_run().submitted_at)

    def test_the_submit_function(self):
        """Test that a submit names a tool as its users know it."""
        provider = self.provider()
        provider.resource_tools_offered = True
        provider.plugins = []
        provider.available_functions = {SUBMIT_FUNCTION: mock.Mock(), "get_weather": mock.Mock()}
        with mock.patch.object(
            OpenAICompatibleHarness,
            "tool_display_name",
            side_effect=lambda name: {SUBMIT_FUNCTION: "place_order"}.get(name, name),
        ):
            self.assertEqual(provider.submit_function("place_order", "pizza_order"), SUBMIT_FUNCTION)
            self.assertEqual(provider.submit_function("get_weather", "pizza_order"), "get_weather")
            self.assertIsNone(provider.submit_function("book_session", "pizza_order"))

    def test_a_blocked_submission(self):
        """Test that a record whose call a Guardrail blocked isn't submitted."""
        interview = self.hold("triage.yaml")
        self.send("Hello")
        provider = self.provider()
        provider.messages = []
        with (
            mock.patch.object(OpenAICompatibleHarness, "submit_function", return_value=SUBMIT_FUNCTION),
            mock.patch.object(OpenAICompatibleHarness, "screen_tool_call", return_value=None),
        ):
            run = self.session_run()
            submission = required(
                provider.submit_record(run, run_record(run, step_named(interview, "billing"))), "submission"
            )
        self.assertEqual((submission.status, submission.reason), ("rejected", "A Guardrail blocked it."))
