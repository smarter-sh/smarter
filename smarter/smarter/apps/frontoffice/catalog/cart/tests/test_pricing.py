"""Test the pricing of a cart's line: the checks of a request, its unit price, and the line that it makes."""

from decimal import Decimal

from smarter.apps.frontoffice.catalog.cart.models import CartLineRequest, CartPick
from smarter.apps.frontoffice.catalog.cart.pricing import priced_line, request_of
from smarter.apps.frontoffice.catalog.cart.tests.helpers import (
    changed_spec,
    cola,
    margherita,
)
from smarter.apps.frontoffice.catalog.tests.helpers import manifest_spec
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestPricedLine(SmarterTestBase):
    """Test :func:`smarter.apps.frontoffice.catalog.cart.pricing.priced_line`."""

    def setUp(self):
        super().setUp()
        self.spec = manifest_spec()

    def test_a_size_sets_the_price_and_toppings_add_to_it(self):
        """A large is 15.50, plus 1.25 for mushrooms and 1.75 for pepperoni: 18.50 each, 37.00 for two."""
        request = margherita("large", ("mushrooms", "pepperoni"), quantity=2)
        request.removals = ["basil"]
        request.note = "well done"
        line, errors = priced_line(self.spec, request, 7)
        self.assertEqual(errors, [])
        assert line is not None
        self.assertEqual((line.lineId, line.itemId, line.name, line.quantity), (7, "margherita", "Margherita", 2))
        self.assertEqual((line.unitPrice, line.total), (Decimal("18.50"), Decimal("37.00")))
        self.assertEqual([modifier.group for modifier in line.modifiers], ["size", "toppings"])
        self.assertEqual([option.id for option in line.modifiers[1].options], ["mushrooms", "pepperoni"])
        self.assertEqual((line.removals, line.note), (["basil"], "well done"))

    def test_an_item_without_options(self):
        line, errors = priced_line(self.spec, cola(3), 1)
        self.assertEqual(errors, [])
        assert line is not None
        self.assertEqual((line.modifiers, line.unitPrice, line.total), ([], Decimal("2"), Decimal("6")))

    def test_refused(self):
        """Each mistake is refused with a message that tells the LLM what to correct, and makes no line."""
        size = CartPick(group="size", options=["large"])
        for request, error in (
            (CartLineRequest(itemId="calzone"), "There is no item calzone. Look it up with find_items."),
            (cola(7), "A line may have at most 6 of Cola."),
            (CartLineRequest(itemId="cola", modifiers=[size]), "Cola has no modifier group size. Its groups: none."),
            (CartLineRequest(itemId="margherita", modifiers=[size, size]), "Modifier group size is picked twice"),
            (margherita("small"), "Size has no option small. Its options: medium, large."),
            (margherita(toppings=("olives",)), "Olives isn't available today. Extra toppings's options: mushrooms"),
            (margherita(toppings=("mushrooms", "mushrooms")), "Mushrooms is picked twice in Extra toppings."),
            (CartLineRequest(itemId="margherita"), "Pick at least 1 of Size (size): medium, large."),
            (
                CartLineRequest(itemId="margherita", modifiers=[CartPick(group="size", options=["medium", "large"])]),
                "Pick at most 1 of Size (size).",
            ),
            (CartLineRequest(itemId="cola", removals=["ice"]), "ice can't be left off Cola. What can: nothing."),
        ):
            with self.subTest(error=error):
                line, errors = priced_line(self.spec, request, 1)
                self.assertIsNone(line)
                self.assertTrue(errors[0].startswith(error), errors)

    def test_an_item_that_is_not_available(self):
        line, errors = priced_line(changed_spec(cola_available=False), cola(), 1)
        self.assertIsNone(line)
        self.assertEqual(errors, ["Cola isn't available today."])

    def test_every_mistake_is_reported_at_once(self):
        """The LLM corrects a request in one try when it hears about every mistake in it."""
        request = margherita("small", ("olives",), quantity=30)
        _, errors = priced_line(self.spec, request, 1)
        self.assertEqual(len(errors), 4, errors)

    def test_request_of_a_line_prices_it_again(self):
        """A line's request makes the same line again, which is how a change or a checkout checks it."""
        request = margherita("medium", ("pepperoni",), quantity=2)
        request.removals = ["basil"]
        line, _ = priced_line(self.spec, request, 3)
        assert line is not None
        again, errors = priced_line(self.spec, request_of(line), 3)
        self.assertEqual(errors, [])
        self.assertEqual(again, line)
