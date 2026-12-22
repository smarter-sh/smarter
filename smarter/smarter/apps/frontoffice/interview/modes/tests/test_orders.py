"""Test an order's lines, total and confirmation: :mod:`smarter.apps.frontoffice.interview.modes.orders`."""

from decimal import Decimal

from smarter.apps.frontoffice.catalog.cart import priced_line
from smarter.apps.frontoffice.catalog.cart.tests.helpers import margherita
from smarter.apps.frontoffice.catalog.tests.helpers import manifest_spec
from smarter.apps.frontoffice.interview.engine import step_named
from smarter.apps.frontoffice.interview.models import InterviewSession
from smarter.apps.frontoffice.interview.modes import (
    CHANGE,
    CONFIRM,
    CONFIRM_STEP,
    InterviewRecordOrder,
    cart_line,
    cart_of,
    confirm_step,
    format_money,
    format_number,
    line_description,
    order_lines,
    order_text,
    price_of,
)
from smarter.apps.frontoffice.interview.modes.tests.helpers import ModesTestBase
from smarter.lib.typing import required


class TestOrders(ModesTestBase):
    """Test an order's lines from priced options and from a cart, its prices, and its confirmation."""

    def test_an_order(self):
        """Test an order's lines, its total and its text."""
        pizzas = step_named(self.order, "pizzas")
        lines = order_lines(pizzas, [1, 3, 1])
        self.assertEqual(
            [(line.item, line.quantity, line.total) for line in lines],
            [("Margherita", 2, Decimal("25.0")), ("Garlic bread", 1, Decimal("4.0"))],
        )
        order = InterviewRecordOrder(currency="EUR", lines=lines, total=Decimal("29.0"))
        self.assertEqual(
            order_text(order), "- 2 × Margherita: 25.00 EUR\n- 1 × Garlic bread: 4.00 EUR\n\nTotal: 29.00 EUR"
        )
        self.assertEqual(
            order_text(InterviewRecordOrder(currency="EUR", total=Decimal("0"))), "- Nothing\n\nTotal: 0.00 EUR"
        )
        self.assertEqual(format_money(Decimal("12.5"), "USD"), "12.50 USD")
        self.assertEqual((format_number(3.0), format_number(2.5)), ("3", "2.5"))

    def test_a_cart_line(self):
        """A line of a cart is a line of the order's record: its item's id and options, removals and note, priced."""
        request = margherita("large", ("mushrooms", "pepperoni"), quantity=2)
        request.removals = ["basil"]
        request.note = "well done"
        line, _ = priced_line(manifest_spec(), request, 1)
        record_line = cart_line(required(line, "line"))
        self.assertEqual((record_line.item, record_line.item_id), ("Margherita", "margherita"))
        self.assertEqual((record_line.price, record_line.total), (Decimal("18.50"), Decimal("37.00")))
        self.assertEqual(record_line.modifiers[1].options, ["mushrooms", "pepperoni"])
        self.assertEqual(
            line_description(record_line),
            'Margherita (Size: Large; Extra toppings: Mushrooms, Pepperoni; no basil; "well done")',
        )
        record_line.modifiers = []
        record_line.removals = []
        record_line.note = ""
        self.assertEqual(line_description(record_line), "Margherita")

    def test_cart_of(self):
        """A run's cart is read back from its JSON with exact prices; a run without one has none."""
        self.assertIsNone(cart_of(InterviewSession()))
        stored = {"currency": "CAD", "lines": [], "subtotal": "0.10"}
        cart = required(cart_of(InterviewSession(cart=stored)), "cart")
        self.assertEqual(cart.subtotal * 3, Decimal("0.30"))

    def test_price_of(self):
        """A price that a manifest wrote as a number is the decimal that it reads as, never the float's binary value."""
        self.assertEqual(price_of(0.1) * 3, Decimal("0.3"))
        self.assertEqual(price_of(12.5), Decimal("12.5"))

    def test_the_confirmation(self):
        """Test the step that confirms an order."""
        step = confirm_step("Place it?")
        self.assertEqual((step.name, step.option_texts, step.prompt), (CONFIRM_STEP, [CONFIRM, CHANGE], "Place it?"))
