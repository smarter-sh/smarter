"""Test what an order's quote tool said, and the order that it prices: :mod:`smarter.apps.frontoffice.interview.modes.quotes`."""

import json
from decimal import Decimal
from unittest import mock

from smarter.apps.frontoffice.interview.models import InterviewSession
from smarter.apps.frontoffice.interview.modes import (
    MAX_CHARGES,
    InterviewQuote,
    InterviewRecordCharge,
    InterviewRecordOrder,
    amount_due,
    order_text,
    quote_failed,
    quote_of,
    quoted_order,
    save_quote,
    saved_quote,
)
from smarter.lib.typing import required

from .helpers import ModesTestBase

DELIVERY = InterviewRecordCharge(label="Delivery", amount=Decimal("4.1"))
"""A delivery fee."""

VAT = InterviewRecordCharge(label="VAT", amount=Decimal("2.90"))
"""A tax."""


class TestQuotes(ModesTestBase):
    """Test each status of a quote tool's result, the amount due, and a run's quote."""

    def test_quoted(self):
        """Test a result that prices the order: its charges are exact decimals, and its total is ignored."""
        result = json.dumps(
            {
                "status": "quoted",
                "charges": [{"label": " Delivery ", "amount": 4.1}, {"label": "VAT", "amount": "2.90"}],
                "message": " Delivery at 7. ",
                "total": 1,
            }
        )
        self.assertEqual(
            quote_of(result),
            InterviewQuote(status="quoted", charges=[DELIVERY, VAT], message="Delivery at 7."),
        )
        self.assertEqual(quote_of('{"status": "quoted"}'), InterviewQuote(status="quoted"))
        discount = quote_of('{"status": "quoted", "charges": [{"label": "Coupon", "amount": -2}]}')
        self.assertEqual(discount.charges[0].amount, Decimal("-2"))

    def test_rejected(self):
        """Test a result that refuses the order, with and without a reason."""
        self.assertEqual(
            quote_of('{"status": "rejected", "reason": "We don\'t deliver there."}'),
            InterviewQuote(status="rejected", reason="We don't deliver there."),
        )
        self.assertEqual(quote_of('{"status": "rejected", "reason": 3}'), InterviewQuote(status="rejected"))

    def test_failures(self):
        """Test results that Smarter can't read, and charges that don't fit."""
        too_many = [{"label": "Fee", "amount": 1}] * (MAX_CHARGES + 1)
        results = {
            "not JSON": "its result isn't JSON",
            "[]": "its result isn't a JSON object",
            '{"status": "ok"}': "its status isn't quoted or rejected",
            json.dumps({"status": "quoted", "charges": too_many}): "its charges don't fit",
            '{"status": "quoted", "charges": {"label": "Fee"}}': "its charges don't fit",
            '{"status": "quoted", "charges": ["Fee"]}': "a charge must be an object",
            '{"status": "quoted", "charges": [{"label": "Fee", "amount": true}]}': "must be a number",
            '{"status": "quoted", "charges": [{"label": "Fee", "amount": "lots"}]}': "isn't a number: lots",
            '{"status": "quoted", "charges": [{"label": "Fee", "amount": "NaN"}]}': "must be a finite number",
            '{"status": "quoted", "charges": [{"label": "", "amount": 1}]}': "its charges don't fit",
        }
        for result, reason in results.items():
            with self.subTest(result=result):
                quote = quote_of(result)
                self.assertEqual(quote.status, "failed")
                self.assertIn(reason, quote.reason)
        self.assertEqual(quote_failed("down"), InterviewQuote(status="failed", reason="down"))

    def test_amount_due(self):
        """Test that the amount due is the order's total plus its charges, exactly."""
        order = InterviewRecordOrder(currency="EUR", total=Decimal("29.0"))
        self.assertEqual(amount_due(order, [DELIVERY, VAT]), Decimal("36.00"))
        self.assertEqual(amount_due(order, []), Decimal("29.0"))

    def test_a_runs_quote(self):
        """Test that a run keeps its quote, prices its order with a quoted one only, and forgets it."""
        order = InterviewRecordOrder(currency="EUR", total=Decimal("29.0"))
        run = InterviewSession(interview=self.order)
        with mock.patch.object(InterviewSession, "save") as save:
            self.assertIsNone(saved_quote(run))
            self.assertEqual(quoted_order(run, order), order)
            # forgetting a quote that the run doesn't have saves nothing.
            save_quote(run, None)
            save.assert_not_called()
            save_quote(run, quote_failed("down"))
            self.assertEqual(quoted_order(run, order), order)
            save_quote(run, InterviewQuote(status="quoted", charges=[DELIVERY, VAT]))
            stored = required(run.quote, "quote")
            self.assertEqual(stored["charges"][0], {"label": "Delivery", "amount": "4.1"})
            priced = quoted_order(run, order)
            self.assertEqual((priced.charges, priced.grand_total), ([DELIVERY, VAT], Decimal("36.00")))
            self.assertEqual(
                order_text(priced),
                "- Nothing\n\nTotal: 29.00 EUR\nDelivery: 4.10 EUR\nVAT: 2.90 EUR\nAmount due: 36.00 EUR",
            )
            save_quote(run, None)
            self.assertIsNone(run.quote)
            # the run keeps its quote in memory: the harness queues the run's save when the prompt ends.
            save.assert_not_called()
