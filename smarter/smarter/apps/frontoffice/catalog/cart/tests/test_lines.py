"""Test the changes to a cart's lines, and the checks of a cart at checkout."""

from decimal import Decimal

from smarter.apps.frontoffice.catalog.cart.const import MAX_LINES
from smarter.apps.frontoffice.catalog.cart.lines import (
    add_line,
    change_line,
    checkout_errors,
    next_line_id,
    recheck,
    remove_line,
)
from smarter.apps.frontoffice.catalog.cart.models import Cart, CartLineChange, CartPick
from smarter.apps.frontoffice.catalog.cart.tests.helpers import (
    changed_spec,
    cola,
    margherita,
)
from smarter.apps.frontoffice.catalog.tests.helpers import manifest_spec
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestCartLines(SmarterTestBase):
    """Test the functions of :mod:`smarter.apps.frontoffice.catalog.cart.lines`."""

    def setUp(self):
        super().setUp()
        self.spec = manifest_spec()
        self.cart = Cart(currency=self.spec.currency)

    def fill(self) -> None:
        """Put two large margheritas, 31.00, and three colas, 6.00, in the cart."""
        self.assertEqual(add_line(self.cart, self.spec, margherita("large", quantity=2)), [])
        self.assertEqual(add_line(self.cart, self.spec, cola(3)), [])

    def test_add_line(self):
        self.fill()
        self.assertEqual([line.lineId for line in self.cart.lines], [1, 2])
        self.assertEqual(self.cart.subtotal, Decimal("37.00"))

    def test_a_refused_line_leaves_the_cart_as_it_was(self):
        self.fill()
        errors = add_line(self.cart, self.spec, cola(7))
        self.assertEqual(errors, ["A line may have at most 6 of Cola."])
        self.assertEqual((len(self.cart.lines), self.cart.subtotal), (2, Decimal("37.00")))

    def test_a_full_cart(self):
        self.fill()
        self.cart.lines = [self.cart.lines[1]] * MAX_LINES
        errors = add_line(self.cart, self.spec, cola())
        self.assertEqual(errors, [f"A cart has at most {MAX_LINES} lines."])

    def test_change_line(self):
        """A change keeps what it doesn't name: a medium with mushrooms is 13.25, and its quantity stays 2."""
        self.fill()
        size = CartPick(group="size", options=["medium"])
        toppings = CartPick(group="toppings", options=["mushrooms"])
        change = CartLineChange(lineId=1, modifiers=[size, toppings], note="cut in squares")
        self.assertEqual(change_line(self.cart, self.spec, change), [])
        line = self.cart.lines[0]
        self.assertEqual((line.quantity, line.unitPrice, line.note), (2, Decimal("13.25"), "cut in squares"))
        self.assertEqual(self.cart.subtotal, Decimal("32.50"))
        self.assertEqual(change_line(self.cart, self.spec, CartLineChange(lineId=2, quantity=1, removals=[])), [])
        self.assertEqual(self.cart.subtotal, Decimal("28.50"))

    def test_a_refused_change_leaves_the_line_as_it_was(self):
        self.fill()
        before = self.cart.model_copy(deep=True)
        self.assertEqual(change_line(self.cart, self.spec, CartLineChange(lineId=3)), ["The cart has no line 3."])
        errors = change_line(self.cart, self.spec, CartLineChange(lineId=2, quantity=9))
        self.assertEqual(errors, ["A line may have at most 6 of Cola."])
        self.assertEqual(self.cart, before)

    def test_remove_line(self):
        """A removed line's id isn't given to the next line, so the LLM never changes the wrong one."""
        self.fill()
        self.assertEqual(remove_line(self.cart, 9), ["The cart has no line 9."])
        self.assertEqual(remove_line(self.cart, 1), [])
        self.assertEqual((len(self.cart.lines), self.cart.subtotal), (1, Decimal("6")))
        self.assertEqual(next_line_id(self.cart), 3)

    def test_recheck_reprices_and_reports(self):
        """A price that changed since a line was added is reported and applied; a line that can't be ordered stays."""
        self.fill()
        spec = changed_spec(large_price="16.00", cola_available=False)
        messages = recheck(self.cart, spec)
        self.assertEqual(
            messages,
            [
                "The price of line 1 (Margherita) changed from 15.50 to 16.00.",
                "Line 2 (Cola) can't be ordered as it is: Cola isn't available today.",
            ],
        )
        self.assertEqual(self.cart.lines[0].total, Decimal("32.00"))
        self.assertEqual(self.cart.subtotal, Decimal("38.00"))

    def test_checkout_errors(self):
        self.assertEqual(checkout_errors(self.cart, self.spec), ["The cart is empty: add something to it first."])
        self.fill()
        self.assertEqual(checkout_errors(self.cart, self.spec), [])
