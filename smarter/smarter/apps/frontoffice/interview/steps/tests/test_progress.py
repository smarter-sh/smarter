"""Test how far a person is through a run: :mod:`smarter.apps.frontoffice.interview.steps.progress`."""

from smarter.apps.frontoffice.catalog.cart import Cart, add_line
from smarter.apps.frontoffice.catalog.cart.tests.helpers import cola, margherita
from smarter.apps.frontoffice.catalog.tests.helpers import manifest_spec
from smarter.apps.frontoffice.interview.models import InterviewSession
from smarter.apps.frontoffice.interview.steps import (
    cart_progress,
)
from smarter.apps.frontoffice.interview.steps.tests.helpers import StepsTestBase
from smarter.lib.typing import required


class TestProgress(StepsTestBase):
    """Test an order's cart in the chat's progress."""

    def test_cart_progress(self):
        """The chat gets the cart's lines with their options as text, and its amounts as exact decimal strings."""
        self.assertIsNone(cart_progress(InterviewSession()))
        spec = manifest_spec()
        cart = Cart(currency=spec.currency)
        add_line(cart, spec, margherita("large", ("mushrooms",), quantity=2))
        add_line(cart, spec, cola())
        progress = required(cart_progress(InterviewSession(cart=cart.model_dump(mode="json"))), "progress")
        self.assertEqual((progress.currency, progress.subtotal), ("CAD", "35.50"))
        first = progress.lines[0]
        self.assertEqual(first.options, ["Size: Large", "Extra toppings: Mushrooms"])
        self.assertEqual((first.quantity, first.unit_price, first.total), (2, "16.75", "33.50"))
        self.assertEqual(progress.lines[1].options, [])
