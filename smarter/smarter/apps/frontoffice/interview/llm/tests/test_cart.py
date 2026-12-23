"""
Test the cart tools of an order Interview: :mod:`smarter.apps.frontoffice.interview.llm.cart`.

Each test calls the tools as the harness does when the LLM calls them, with the arguments that the LLM sends, and
reads the cart that they save to the run.
"""

import json
import secrets
from decimal import Decimal
from typing import Union

from pydantic import BaseModel, ValidationError

from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.frontoffice.catalog.cart import Cart, CartLineRequest
from smarter.apps.frontoffice.catalog.models import Catalog
from smarter.apps.frontoffice.catalog.tests.helpers import catalog_of
from smarter.apps.frontoffice.interview.engine import step_named
from smarter.apps.frontoffice.interview.llm.cart import (
    ADD_LINE,
    CHANGE_LINE,
    CHECKOUT,
    FIND_ITEMS,
    REMOVE_LINE,
    TOOLS,
    VIEW_CART,
    CartToolkit,
    cart_instructions,
)
from smarter.apps.frontoffice.interview.models import Interview, InterviewSession
from smarter.apps.frontoffice.interview.modes import cart_of
from smarter.apps.frontoffice.interview.tests.helpers import interview_of
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.lib.openai.tools import arguments_of, validation_errors
from smarter.lib.typing import SmarterDictType, required

LARGE_MARGHERITAS: SmarterDictType = {
    "itemId": "margherita",
    "quantity": 2,
    "modifiers": [{"group": "size", "options": ["large"]}],
}
"""What the LLM sends to add two large margheritas, at 15.50 each."""


class TestCartToolkit(TestAccountMixin):
    """Test the cart tools against a run of an order whose Catalog is the Catalog app's test menu."""

    def setUp(self):
        super().setUp()
        self.catalog = catalog_of(f"test_cart_{self.hash_suffix}")
        self.catalog.user_profile = self.user_profile
        self.catalog.save()
        self.addCleanup(Catalog.objects.filter(pk=self.catalog.pk).delete)
        self.interview = interview_of("cart_order.yaml")
        self.interview.name = f"test_cart_{self.hash_suffix}"
        self.interview.user_profile = self.user_profile
        self.interview.catalog = self.catalog
        self.interview.save()
        # the Interview is deleted before the Catalog, which protects it.
        self.addCleanup(Interview.objects.filter(pk=self.interview.pk).delete)
        llmclient = LLMClient.objects.create(name=f"test_cart_{self.hash_suffix}", user_profile=self.user_profile)
        self.addCleanup(LLMClient.objects.filter(pk=llmclient.pk).delete)
        prompt = Prompt.objects.create(
            session_key=secrets.token_hex(32),
            user_profile=self.user_profile,
            llmclient=llmclient,
            ip_address="192.1.1.1",
            user_agent="unit test",
            url="https://www.example.com",
        )
        self.session = InterviewSession.objects.create(prompt=prompt, interview=self.interview, current_step="cart")
        self.toolkit = CartToolkit(self.session)

    def call(self, function_name: str, arguments: object = None) -> SmarterDictType:
        """Call a tool, with its arguments as the LLM sends them: a JSON string."""
        text = json.dumps(arguments or {})
        result = self.raw_call(function_name, text)
        return result

    def raw_call(self, function_name: str, text: str) -> SmarterDictType:
        """Call a tool with the text of its arguments as it is, which may not even be JSON."""
        result = self.toolkit.call(function_name, text)
        assert isinstance(result, dict)
        return result

    def saved_cart(self) -> Cart:
        """The run's cart, as the tools left it: they change the prompt's own run, whose save the harness queues."""
        return required(cart_of(self.session), "cart")

    def test_tools(self):
        """The toolkit offers a tool for each of its functions, and knows its own functions from others."""
        names = [tool["function"]["name"] for tool in self.toolkit.tools]
        self.assertEqual(names, list(TOOLS))
        self.assertTrue(self.toolkit.is_cart_function(CHECKOUT))
        self.assertFalse(self.toolkit.is_cart_function("get_weather"))
        self.assertEqual(self.toolkit.call("get_weather"), {"error": "get_weather is not a cart tool."})

    def test_add_line_tool_names_the_request_fields(self):
        """The add-line tool tells the LLM exactly the fields that CartLineRequest validates, inlined."""
        tools = {tool["function"]["name"]: tool for tool in self.toolkit.tools}
        parameters = tools[ADD_LINE]["function"]["parameters"]
        self.assertEqual(set(parameters["properties"]), set(CartLineRequest.model_fields))
        self.assertEqual(parameters["required"], ["itemId"])
        self.assertNotIn("$ref", json.dumps(parameters))

    def test_an_interview_without_a_catalog_has_no_cart(self):
        self.interview.catalog = None
        with self.assertRaisesRegex(ValueError, "has no catalog, so it has no cart"):
            CartToolkit(self.session)

    def test_toolkit_protocol(self):
        """A cart's call keeps its name, is charged to the Catalog, is never budgeted beforehand, and never cached."""
        self.assertTrue(self.toolkit.owns(CHECKOUT))
        self.assertFalse(self.toolkit.owns("get_weather"))
        self.assertEqual(self.toolkit.display_name(VIEW_CART), VIEW_CART)
        self.assertIsNone(self.toolkit.budget_resource(VIEW_CART))
        answer = self.toolkit.answer(VIEW_CART, {})
        assert isinstance(answer.output, dict)
        self.assertEqual(answer.output["status"], "ok")
        self.assertEqual(answer.resource_locators, [self.catalog.record_locator])
        self.assertEqual(answer.record, {})
        self.assertFalse(self.toolkit.cacheable(VIEW_CART, answer))

    def test_find_items(self):
        result = self.call(FIND_ITEMS, {"query": "vegetarian"})
        self.assertEqual(result["currency"], "CAD")
        self.assertEqual([item["id"] for item in result["items"]], ["margherita"])

    def test_a_cart_from_start_to_checkout(self):
        result = self.call(VIEW_CART)
        self.assertEqual((result["status"], result["cart"]["lines"]), ("ok", []))
        result = self.call(ADD_LINE, LARGE_MARGHERITAS)
        self.assertEqual((result["status"], result["errors"]), ("ok", []))
        self.assertEqual(result["cart"]["subtotal"], "31.00")
        self.call(ADD_LINE, {"itemId": "cola", "quantity": 2})
        result = self.call(CHANGE_LINE, {"lineId": 1, "quantity": 1})
        self.assertEqual(result["cart"]["subtotal"], "19.50")
        self.call(REMOVE_LINE, {"lineId": 2})
        self.assertFalse(self.toolkit.checked_out)
        result = self.call(CHECKOUT)
        self.assertEqual(result["status"], "checked_out")
        self.assertTrue(self.toolkit.checked_out)
        cart = self.saved_cart()
        self.assertEqual(([line.name for line in cart.lines], cart.subtotal), (["Margherita"], Decimal("15.50")))

    def test_a_refused_call_changes_nothing(self):
        """The LLM is told what to correct, in words that name the field, and the cart stays as it was."""
        self.call(ADD_LINE, LARGE_MARGHERITAS)
        result = self.call(ADD_LINE, {"itemId": "margherita"})
        self.assertEqual(result["status"], "invalid")
        self.assertEqual(result["errors"], ["Pick at least 1 of Size (size): medium, large."])
        self.assertEqual(len(result["cart"]["lines"]), 1)
        result = self.call(ADD_LINE, {"itemId": "cola", "quantity": 0, "size": "large"})
        self.assertEqual(result["status"], "invalid")
        self.assertEqual(len(result["errors"]), 2, result["errors"])
        self.assertTrue(result["errors"][0].startswith("quantity: "))
        result = self.call(CHECKOUT, {"now": True})
        self.assertEqual((result["status"], self.toolkit.checked_out), ("invalid", False))

    def test_an_empty_cart_is_not_checked_out(self):
        result = self.call(CHECKOUT)
        self.assertEqual(result["errors"], ["The cart is empty: add something to it first."])
        self.assertFalse(self.toolkit.checked_out)

    def test_arguments_that_are_not_an_object(self):
        result = self.raw_call(ADD_LINE, "[1, 2]")
        self.assertEqual((result["status"], result["errors"]), ("invalid", ["The arguments are not a JSON object."]))
        result = self.raw_call(ADD_LINE, "{not json")
        self.assertEqual(result["status"], "invalid")

    def test_arguments_of(self):
        """The LLM may send no arguments at all, or an empty string, for a tool that takes none."""
        nothing: tuple[Union[SmarterDictType, str, None], ...] = (None, "", "  ", {})
        for arguments in nothing:
            with self.subTest(arguments=arguments):
                self.assertEqual(arguments_of(arguments), {})
        self.assertEqual(arguments_of({"lineId": 1}), {"lineId": 1})
        self.assertEqual(arguments_of('{"lineId": 1}'), {"lineId": 1})

    def test_validation_errors(self):
        class Strict(BaseModel):
            """A model that refuses everything but an integer."""

            value: int

        with self.assertRaises(ValidationError) as caught:
            Strict.model_validate("text")
        self.assertEqual(
            validation_errors(caught.exception), ["Input should be a valid dictionary or instance of Strict"]
        )
        with self.assertRaises(ValidationError) as caught:
            Strict.model_validate({"value": "x"})
        self.assertTrue(validation_errors(caught.exception)[0].startswith("value: "))

    def test_cart_instructions(self):
        """The LLM is told what the person was asked, how to use the tools, and the step's own instructions."""
        step = step_named(self.interview, "cart")
        text = cart_instructions(step, self.catalog)
        self.assertIn(f'from the menu "{self.catalog.name}", in step cart', text)
        self.assertIn('The user was asked: "What would you like to order?"', text)
        self.assertIn(f"then call {CHECKOUT}.", text)
        self.assertTrue(text.endswith("Suggest a cola with every pizza."))
        without = step.model_copy(update={"instructions": None})
        self.assertTrue(cart_instructions(without, self.catalog).endswith(f"then call {CHECKOUT}."))
