"""
Test the parts of the Interview manifest that the modes besides survey and quiz add: their sections, an order's.

priced options, and the field, check, outcome and attest steps. See
:mod:`smarter.apps.frontoffice.interview.manifest.models.interview.spec`.
"""

from typing import Any

from pydantic import ValidationError

from smarter.apps.frontoffice.interview.manifest.models.interview.spec import (
    SAMInterviewSpec,
    SAMInterviewSpecOption,
    SAMInterviewSpecStep,
)
from smarter.apps.frontoffice.interview.tests.helpers import get_manifest
from smarter.lib.manifest.exceptions import SAMValidationError
from smarter.lib.typing import required
from smarter.lib.unittest.base_classes import SmarterTestBase

INVALID = (SAMValidationError, ValidationError)

PIZZAS = [
    {"text": "Margherita", "price": 12.5, "maxQuantity": 5},
    {"text": "Pepperoni", "price": 14},
]


def items(**fields: Any) -> dict[str, Any]:
    """Return an order's step, with fields overridden."""
    return {"name": "pizzas", "type": "multipleChoice", "prompt": "Which?", "options": PIZZAS, **fields}


def step(name: str, step_type: str, **fields: Any) -> dict[str, Any]:
    """Return a step of a type, with fields."""
    return {"name": name, "type": step_type, "prompt": name, **fields}


class TestInterviewManifestModes(SmarterTestBase):
    """Test the modes' sections and steps."""

    def spec(self, mode: str, *steps: dict[str, Any], **fields: Any) -> SAMInterviewSpec:
        """Return a spec of a mode, with these steps."""
        return SAMInterviewSpec(**{"mode": mode, "steps": list(steps), **fields})

    def assertSpecInvalid(self, message: str, mode: str, *steps: dict[str, Any], **fields: Any) -> None:
        """Assert that a spec is refused, with an error that has this message."""
        with self.assertRaisesRegex(INVALID, message):
            self.spec(mode, *steps, **fields)

    def assertStepInvalid(self, message: str, **fields: Any) -> None:
        """Assert that a step is refused, with an error that has this message."""
        with self.assertRaisesRegex(INVALID, message):
            SAMInterviewSpecStep(**fields)

    def test_every_mode_loads(self):
        """Test that the test manifest of each mode is valid."""
        for name in ("order", "booking", "application", "triage", "attestation", "poll", "checklist"):
            manifest = get_manifest(f"{name}.yaml")
            self.assertEqual(manifest.spec.mode, name)

    def test_an_order(self):
        """Test an order's priced options, its currency and its submit tool."""
        spec = self.spec("order", items(), order={"currency": "EUR"}, submit={"tool": "place_order"})
        pizzas = spec.steps[0]
        self.assertEqual(pizzas.option_texts, ["Margherita", "Pepperoni"])
        self.assertTrue(pizzas.has_prices)
        # each item may be picked as often as its quantity allows, and once without one.
        self.assertEqual((pizzas.most_items, pizzas.most_picks), (6, 6))
        self.assertEqual([option.price for option in pizzas.priced_options], [12.5, 14])
        self.assertEqual(spec.order.currency if spec.order else None, "EUR")
        self.assertEqual(self.spec("order", items()).order, None)
        # an option written as text, beside priced ones, has no price and is picked once.
        mixed = SAMInterviewSpecStep(**items(options=[*PIZZAS, "Napkins"]))
        self.assertEqual(mixed.priced_options[2], SAMInterviewSpecOption(text="Napkins"))
        self.assertEqual(SAMInterviewSpecOption(text="7").quantity_limit, 1)

    def test_an_order_is_refused(self):
        """Test the rules of an order's step and its sections."""
        self.assertSpecInvalid(
            "an order needs order.catalog and a cart step, or a multipleChoice whose options have prices",
            "order",
            step("a", "field"),
        )
        self.assertSpecInvalid("options with a price are only for mode: order", "survey", items())
        self.assertSpecInvalid("order: is only for mode: order", "survey", step("a", "content"), order={})
        self.assertSpecInvalid("currency", "order", items(), order={"currency": "euros"})
        self.assertStepInvalid("only for multipleChoice steps", **items(type="pair"))
        self.assertStepInvalid("isn't scored", **items(correct=["Margherita"]))
        self.assertStepInvalid("generate can't fill them in", **items(generate={"instructions": "Pick pizzas."}))
        self.assertStepInvalid("more than the items", **items(maxPicks=7))
        self.assertStepInvalid("less than or equal to 99", **items(options=[{"text": "a", "maxQuantity": 100}, "b"]))
        self.assertStepInvalid("greater than or equal to 0", **items(options=[{"text": "a", "price": -1}, "b"]))
        self.assertStepInvalid("put quotes around", **items(options=[{"text": True}, "b"]))

    def test_an_order_from_a_catalog(self):
        """Test an order whose items come from a Catalog, in a cart step, in the Catalog's currency."""
        cart = step("cart", "cart", instructions="Suggest a drink.")
        spec = self.spec("order", cart, step("address", "field"), order={"catalog": "menu"})
        self.assertEqual(spec.order.catalog if spec.order else None, "menu")
        self.assertEqual(spec.steps[0].instructions, "Suggest a drink.")
        manifest = get_manifest("cart_order.yaml")
        self.assertEqual(manifest.spec.steps[0].type, "cart")

    def test_an_order_from_a_catalog_is_refused(self):
        """Test that a cart and a Catalog go together, once each, and that the Catalog sets the currency."""
        cart = step("cart", "cart")
        catalog = {"catalog": "menu"}
        self.assertSpecInvalid("step cart: a cart needs order.catalog", "order", cart)
        self.assertSpecInvalid("exactly one cart step", "order", items(), order=catalog)
        self.assertSpecInvalid("exactly one cart step", "order", cart, step("more", "cart"), order=catalog)
        self.assertSpecInvalid("leave currency out", "order", cart, order={**catalog, "currency": "EUR"})
        self.assertSpecInvalid("cart steps are only for mode: order", "survey", cart)
        self.assertStepInvalid("instructions is only for cart steps", **step("a", "text", instructions="Be brief."))

    def test_fields(self):
        """Test a field's format, range, pattern and whether it is required."""
        age = SAMInterviewSpecStep(**step("age", "field", format="number", minValue=16, maxValue=120))
        self.assertEqual((age.field_format, age.is_required), ("number", True))
        website = SAMInterviewSpecStep(**step("website", "field", required=False))
        self.assertEqual((website.field_format, website.is_required), ("text", False))
        self.assertStepInvalid("only for a field whose format is number", **step("a", "field", minValue=1))
        self.assertStepInvalid("only for a field whose format is number", **step("a", "text", maxValue=1))
        self.assertStepInvalid(
            "minValue is more than maxValue", **step("a", "field", format="number", minValue=2, maxValue=1)
        )
        self.assertStepInvalid("required is only for field steps", **step("a", "text", required=True))
        self.assertStepInvalid("format is only for field steps", **step("a", "text", format="email"))
        self.assertStepInvalid("is not a regular expression", **step("a", "field", pattern="[a-"))
        self.assertStepInvalid("format", **step("a", "field", format="postcode"))

    def test_address_and_datetime_fields(self):
        """Test an address field, a datetime field's time zone and future, and the steps that may not have them."""
        address = SAMInterviewSpecStep(**step("address", "field", format="address"))
        self.assertEqual(address.field_format, "address")
        when = SAMInterviewSpecStep(**step("when", "field", format="datetime", timezone="America/Toronto", future=True))
        self.assertEqual((when.timezone, when.future), ("America/Toronto", True))
        self.assertStepInvalid(
            "'Mars/Olympus' is not a time zone",
            **step("when", "field", format="datetime", timezone="Mars/Olympus"),
        )
        only_datetime = "timezone and future are only for a field whose format is datetime"
        self.assertStepInvalid(only_datetime, **step("a", "field", format="date", timezone="UTC"))
        self.assertStepInvalid(only_datetime, **step("a", "field", future=True))
        self.assertStepInvalid(only_datetime, **step("a", "text", future=False))
        manifest = get_manifest("delivery.yaml")
        self.assertEqual([each.field_format for each in manifest.spec.steps], ["address", "datetime", "datetime"])

    def test_a_validator(self):
        """Test a field's validator tool, which only a field may have, and which names a tool."""
        address = SAMInterviewSpecStep(
            **step("address", "field", format="address", validator={"tool": "check_address"})
        )
        self.assertEqual(required(address.validator, "validator").tool, "check_address")
        self.assertStepInvalid(
            "validator is only for field steps", **step("a", "text", validator={"tool": "check_address"})
        )
        self.assertStepInvalid("tool", **step("a", "field", validator={"tool": ""}))
        self.assertStepInvalid("tool", **step("a", "field", validator={}))
        manifest = get_manifest("validated_delivery.yaml")
        tools = [required(each.validator, "validator").tool for each in manifest.spec.steps]
        self.assertEqual(tools, ["check_address", "check_code"])

    def test_the_steps_of_a_mode(self):
        """Test that the outcome, attest and check steps belong to their modes, which need them."""
        self.assertSpecInvalid("outcome steps are only for mode: triage", "survey", step("a", "outcome"))
        self.assertSpecInvalid("attest steps are only for mode: attestation", "survey", step("a", "attest"))
        self.assertSpecInvalid("check steps are only for mode: checklist", "survey", step("a", "check"))
        self.assertSpecInvalid("a triage needs at least one outcome step", "triage", step("a", "content"))
        self.assertSpecInvalid("an? attestation needs at least one attest", "attestation", step("a", "content"))
        self.assertSpecInvalid("a checklist needs at least one check", "checklist", step("a", "content"))
        self.assertStepInvalid("an outcome ends the Interview", **step("a", "outcome", next=[{"goTo": "end"}]))
        self.assertStepInvalid("route is only for outcome steps", **step("a", "content", route="billing"))
        outcome = SAMInterviewSpecStep(**step("a", "outcome", route="billing"))
        self.assertEqual(outcome.route, "billing")

    def test_a_check_names_its_results(self):
        """Test that a check's rules may name pass, fail and na."""
        check = SAMInterviewSpecStep(**step("exits", "check", next=[{"when": ["fail"], "goTo": "end"}]))
        self.assertEqual(check.possible_answers(), ["pass", "fail", "na"])
        self.assertStepInvalid(
            "'broken' is not an answer", **step("a", "check", next=[{"when": ["broken"], "goTo": "end"}])
        )

    def test_a_poll(self):
        """Test a poll's section and its defaults."""
        spec = self.spec("poll", step("a", "rating"), poll={"anonymous": True})
        poll = spec.poll
        self.assertIsNotNone(poll)
        if poll is not None:
            self.assertEqual((poll.showResults, poll.anonymous), ("afterVote", True))
        self.assertSpecInvalid("poll: is only for mode: poll", "survey", step("a", "rating"), poll={})
        self.assertSpecInvalid("showResults", "poll", step("a", "rating"), poll={"showResults": "weekly"})

    def test_submit(self):
        """Test that only the modes that send a record name a submit tool."""
        spec = self.spec("checklist", step("a", "check"), submit={"tool": "file_report"})
        self.assertEqual(spec.submit.tool if spec.submit else None, "file_report")
        self.assertSpecInvalid("submit: is only for modes", "survey", step("a", "content"), submit={"tool": "x"})
        # the manifest reads an empty tool as none.
        self.assertSpecInvalid("submit.tool", "application", step("a", "field"), submit={"tool": ""})

    def test_a_quote(self):
        """Test that only an order names a quote tool, which prices it."""
        spec = self.spec("order", items(), quote={"tool": "price_order"})
        self.assertEqual(required(spec.quote, "quote").tool, "price_order")
        self.assertSpecInvalid("quote: is only for mode: order", "application", step("a", "field"), quote={"tool": "x"})
        self.assertSpecInvalid("quote.tool", "order", items(), quote={"tool": ""})
        manifest = get_manifest("quoted_order.yaml")
        self.assertEqual(required(manifest.spec.quote, "quote").tool, "price_order")

    def test_the_confirm_step_is_reserved(self):
        """Test that a step can't take the name of the step that Smarter adds to confirm an order."""
        self.assertStepInvalid("reserved", **step("smarter_confirm", "content"))
