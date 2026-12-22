"""
Test the tools of Stackademy's enrollment Interview, :mod:`smarter.apps.backoffice.api.v1.demos.views.stackademy_enrollment`.

The endpoints read the ``stackademy`` database's promo codes and tax rates through a SqlConnection. These tests
give them the rows instead, from ``data/stackademy_web_rows.yaml``, which copies rows of Stackademy's generated
``backoffice.sql``.
"""

import os
from datetime import date
from decimal import Decimal
from http import HTTPStatus
from unittest import mock

import yaml
from django.test import Client
from django.urls import reverse

from smarter.apps.backoffice.api.v1.demos.urls import ApiV1DemoUrls
from smarter.apps.backoffice.api.v1.demos.views import stackademy_enrollment
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.frontoffice.interview.formats import InterviewAddress
from smarter.apps.frontoffice.interview.modes import (
    InterviewRecord,
    InterviewRecordAnswer,
    InterviewRecordOrder,
    InterviewRecordOrderLine,
)
from smarter.lib import json

PASSWORD = "a-stackademy-password"
MODULE = "smarter.apps.backoffice.api.v1.demos.views.stackademy_enrollment"
TODAY = date(2027, 3, 1)
HERE = os.path.dirname(os.path.abspath(__file__))

with open(os.path.join(HERE, "data", "stackademy_web_rows.yaml"), encoding="utf-8") as rows_file:
    ROWS = yaml.safe_load(rows_file)

CODES = [stackademy_enrollment.StackademyPromoCode.model_validate(row) for row in ROWS["promo_codes"]]
RATES = [stackademy_enrollment.StackademyTaxRate.model_validate(row) for row in ROWS["tax_rates"]]


def enrollment(
    promo_code: str = "", region: str = "ON", country: str = "CA", currency: str = "USD", lines: int = 1
) -> InterviewRecord:
    """
    Build the record of an enrollment in one course of 1,450.00, as the Interview's harness builds it.

    :param promo_code: What the person wrote for the promo code, or empty to skip the field.
    :param region: The billing address's region.
    :param country: The billing address's country.
    :param currency: The order's currency.
    :param lines: How many lines the cart has: 0 or 1.
    :returns: The record.
    """
    order_lines = []
    if lines:
        line = InterviewRecordOrderLine(
            item="A course",
            item_id="a_course",
            quantity=1,
            price=Decimal("1450.00"),
            total=Decimal("1450.00"),
        )
        order_lines.append(line)
    total = Decimal("1450.00") * lines
    order = InterviewRecordOrder(currency=currency, catalog="stackademy_courses", lines=order_lines, total=total)
    address = InterviewAddress(
        line1="1 King St W", city="Toronto", region=region, postal_code="M5H 1A1", country=country
    )
    answers = [InterviewRecordAnswer(step="billing_address", question="Billing address?", value=address)]
    if promo_code:
        answers.append(InterviewRecordAnswer(step="promo_code", question="Promo code?", other=promo_code))
    record = InterviewRecord(
        interview="stackademy_enrollment", version="1.0.0", mode="order", run=7, answers=answers, order=order
    )
    return record


class TestPromoCodes(TestAccountMixin):
    """Check_promo_code() answers with the validator protocol."""

    def test_a_valid_code(self):
        """A code in use is valid, written as Stackademy writes it, whatever its case and spaces."""
        validation = stackademy_enrollment.check_promo_code(" welcome 10 ", CODES, TODAY)
        self.assertEqual(validation.status, "valid")
        self.assertEqual(validation.value, "WELCOME10")

    def test_an_expired_code(self):
        validation = stackademy_enrollment.check_promo_code("FALL24", CODES, TODAY)
        self.assertEqual(validation.status, "invalid")
        self.assertEqual(validation.reason, "The promo code FALL24 expired on 2024-12-31.")

    def test_a_code_that_has_not_started(self):
        validation = stackademy_enrollment.check_promo_code("WELCOME10", CODES, date(2025, 6, 1))
        self.assertEqual(validation.status, "invalid")
        self.assertEqual(validation.reason, "The promo code WELCOME10 starts on 2026-01-01.")

    def test_a_code_that_is_nearly_one(self):
        """A misspelt code gets the codes in use that are like it, and never an expired one."""
        validation = stackademy_enrollment.check_promo_code("CAREER2O", CODES, TODAY)
        self.assertEqual(validation.status, "suggestions")
        self.assertEqual(validation.suggestions, ["CAREER20"])
        self.assertEqual(stackademy_enrollment.check_promo_code("FALL42", CODES, TODAY).status, "invalid")

    def test_an_unknown_code(self):
        validation = stackademy_enrollment.check_promo_code("FREESTUFF", CODES, TODAY)
        self.assertEqual(validation.status, "invalid")
        self.assertEqual(validation.reason, "There is no promo code FREESTUFF.")


class TestTaxRates(TestAccountMixin):
    """Tax_rate_of() finds a region's tax by its code or its name, or else the country's."""

    def address(self, region: str, country: str) -> InterviewAddress:
        return InterviewAddress(line1="1 Main St", city="A city", region=region, country=country)

    def test_by_code_and_by_name(self):
        for region in ("ON", "on", "Ontario", " ontario "):
            with self.subTest(region=region):
                rate = stackademy_enrollment.tax_rate_of(self.address(region, "CA"), RATES)
                self.assertIsNotNone(rate)
                self.assertEqual(rate.tax_name if rate else None, "HST")

    def test_a_country_s_tax(self):
        rate = stackademy_enrollment.tax_rate_of(self.address("Greater London", "gb"), RATES)
        self.assertEqual(rate.tax_name if rate else None, "VAT")

    def test_no_tax(self):
        """A region that isn't listed, in a country without a national rate, pays none."""
        self.assertIsNone(stackademy_enrollment.tax_rate_of(self.address("MB", "CA"), RATES))
        self.assertIsNone(stackademy_enrollment.tax_rate_of(self.address("", "JP"), RATES))


class TestQuotes(TestAccountMixin):
    """Quote_enrollment() prices the promo code's discount, then the tax on the rest."""

    def test_a_discount_and_a_tax(self):
        """CAREER20 takes 290.00 off 1,450.00, and Ontario's HST is 13% of the 1,160.00 left."""
        quote = stackademy_enrollment.quote_enrollment(enrollment("career20"), CODES, RATES, TODAY)
        self.assertEqual(quote.status, "quoted")
        charges = [(charge.label, charge.amount) for charge in quote.charges]
        self.assertEqual(
            charges,
            [("Promo code CAREER20, 20% off", Decimal("-290.00")), ("HST 13% (Ontario)", Decimal("150.80"))],
        )
        self.assertTrue(quote.message)

    def test_a_rate_with_a_fraction(self):
        """Quebec's 14.98% is written as is, and rounded to the cent."""
        quote = stackademy_enrollment.quote_enrollment(enrollment(region="QC"), CODES, RATES, TODAY)
        self.assertEqual(quote.charges[0].label, "GST and QST 14.98% (Quebec)")
        self.assertEqual(quote.charges[0].amount, Decimal("217.21"))

    def test_a_country_s_tax_and_no_tax(self):
        quote = stackademy_enrollment.quote_enrollment(enrollment(region="", country="GB"), CODES, RATES, TODAY)
        self.assertEqual(quote.charges[0].label, "VAT 20% (GB)")
        untaxed = stackademy_enrollment.quote_enrollment(enrollment(region="", country="JP"), CODES, RATES, TODAY)
        self.assertEqual(untaxed.status, "quoted")
        self.assertEqual(untaxed.charges, [])

    def test_rejections(self):
        """An empty cart, another currency, and a promo code that isn't valid today are rejected."""
        cases = (
            (enrollment(lines=0), "The cart has no courses."),
            (enrollment(currency="CAD"), "Stackademy prices its courses in USD."),
            (enrollment("FALL24"), "The promo code FALL24 expired on 2024-12-31."),
        )
        for record, reason in cases:
            with self.subTest(reason=reason):
                quote = stackademy_enrollment.quote_enrollment(record, CODES, RATES, TODAY)
                self.assertEqual(quote.status, "rejected")
                self.assertEqual(quote.reason, reason)

    def test_a_skipped_code(self):
        """A promo code field that the person skipped keeps the word skip, and the quote has no discount."""
        quote = stackademy_enrollment.quote_enrollment(enrollment("skip"), CODES, RATES, TODAY)
        self.assertEqual(quote.status, "quoted")
        self.assertEqual([charge.label for charge in quote.charges], ["HST 13% (Ontario)"])

    def test_a_validated_code(self):
        """The validator's value, when Smarter kept it, is the code that the quote reads."""
        record = enrollment()
        record.answers.append(
            InterviewRecordAnswer(step="promo_code", question="Promo code?", other="x", value="WELCOME10")
        )
        quote = stackademy_enrollment.quote_enrollment(record, CODES, RATES, TODAY)
        self.assertEqual(quote.charges[0].label, "Promo code WELCOME10, 10% off")


class TestSubmissions(TestAccountMixin):
    """Submit_enrollment() accepts an enrollment with a confirmation number, and writes nothing."""

    def test_accepted(self):
        submission = stackademy_enrollment.submit_enrollment(enrollment())
        self.assertEqual(submission.status, "accepted")
        self.assertRegex(submission.confirmation, r"^STK-[0-9A-F]{8}$")
        self.assertIn(submission.confirmation, submission.message)
        self.assertEqual(stackademy_enrollment.submit_enrollment(enrollment()).confirmation, submission.confirmation)
        self.assertNotEqual(
            stackademy_enrollment.submit_enrollment(enrollment("WELCOME10")).confirmation, submission.confirmation
        )

    def test_an_empty_cart(self):
        submission = stackademy_enrollment.submit_enrollment(enrollment(lines=0))
        self.assertEqual(submission.status, "rejected")


class TestStackademyRows(TestAccountMixin):
    """The rows come from the Smarter account's stackademy_web_db SqlConnection."""

    def setUp(self):
        super().setUp()
        stackademy_enrollment.stackademy_rows.invalidate("promo_codes")
        self.addCleanup(stackademy_enrollment.stackademy_rows.invalidate, "promo_codes")
        patcher = mock.patch(f"{MODULE}.smarter_cached_objects", mock.Mock(smarter_account=self.account))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_no_connection(self):
        """Without the connection, the database is unavailable."""
        with mock.patch(f"{MODULE}.STACKADEMY_WEB_CONNECTION_NAME", f"stackademy_{self.hash_suffix}".lower()):
            with self.assertRaises(stackademy_enrollment.StackademyUnavailableError):
                stackademy_enrollment.stackademy_connection()

    def test_rows(self):
        """A table's rows are read once, with a query that names only the table."""
        connection = mock.Mock(execute_query=mock.Mock(return_value=json.dumps(ROWS["promo_codes"])))
        with mock.patch(f"{MODULE}.SqlConnection") as sql_connection:
            sql_connection.objects.filter.return_value.first.return_value = connection
            codes = stackademy_enrollment.promo_codes()
            stackademy_enrollment.promo_codes()
        self.assertEqual([code.code for code in codes], [code.code for code in CODES])
        connection.execute_query.assert_called_once_with(stackademy_enrollment.STACKADEMY_QUERIES["promo_codes"])

    def test_a_failed_query(self):
        connection = mock.Mock(execute_query=mock.Mock(return_value=False))
        with mock.patch(f"{MODULE}.stackademy_connection", return_value=connection):
            with self.assertRaises(stackademy_enrollment.StackademyUnavailableError):
                stackademy_enrollment.stackademy_rows("promo_codes")


class TestEnrollmentViews(TestAccountMixin):
    """The three endpoints, with and without the password."""

    def setUp(self):
        super().setUp()

        def rows(table):
            return ROWS[table]

        replacements = (
            mock.patch(f"{MODULE}.stackademy_rows", side_effect=rows),
            mock.patch(
                "smarter.apps.backoffice.api.v1.demos.views.stackademy.stackademy_password", return_value=PASSWORD
            ),
            mock.patch(f"{MODULE}.timezone.localdate", return_value=TODAY),
        )
        for patcher in replacements:
            patcher.start()
            self.addCleanup(patcher.stop)

    def post(self, name: str, body, token: str = PASSWORD):
        """POST a JSON body to one of the endpoints, with ``token`` as the bearer token."""
        url = reverse(ApiV1DemoUrls.namespace + name)
        return Client().post(
            url, json.dumps(body), content_type="application/json", headers={"Authorization": f"Bearer {token}"}
        )

    def test_urls(self):
        self.assertEqual(
            reverse(ApiV1DemoUrls.namespace + ApiV1DemoUrls.STACKADEMY_PROMO_CODE_CHECK),
            "/api/v1/demos/stackademy/promo-codes/check/",
        )
        self.assertEqual(
            reverse(ApiV1DemoUrls.namespace + ApiV1DemoUrls.STACKADEMY_ENROLLMENT_QUOTE),
            "/api/v1/demos/stackademy/enrollments/quote/",
        )
        self.assertEqual(
            reverse(ApiV1DemoUrls.namespace + ApiV1DemoUrls.STACKADEMY_ENROLLMENT),
            "/api/v1/demos/stackademy/enrollments/",
        )

    def test_check_a_promo_code(self):
        arguments = {"step": "promo_code", "question": "Promo code?", "answer": "career20", "value": None}
        response = self.post(ApiV1DemoUrls.STACKADEMY_PROMO_CODE_CHECK, arguments)
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertEqual(response.json()["status"], "valid")
        self.assertEqual(response.json()["value"], "CAREER20")

    def test_quote(self):
        record = enrollment("WELCOME10").model_dump(mode="json")
        response = self.post(ApiV1DemoUrls.STACKADEMY_ENROLLMENT_QUOTE, record)
        self.assertEqual(response.status_code, HTTPStatus.OK)
        quote = response.json()
        self.assertEqual(quote["status"], "quoted")
        self.assertEqual([charge["amount"] for charge in quote["charges"]], ["-145.00", "169.65"])

    def test_submit(self):
        record = enrollment().model_dump(mode="json")
        response = self.post(ApiV1DemoUrls.STACKADEMY_ENROLLMENT, record)
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertEqual(response.json()["status"], "accepted")

    def test_a_body_that_is_not_a_record(self):
        for name in (
            ApiV1DemoUrls.STACKADEMY_PROMO_CODE_CHECK,
            ApiV1DemoUrls.STACKADEMY_ENROLLMENT_QUOTE,
            ApiV1DemoUrls.STACKADEMY_ENROLLMENT,
        ):
            with self.subTest(name=name):
                self.assertEqual(self.post(name, {"nothing": 1}).status_code, HTTPStatus.BAD_REQUEST)

    def test_unauthenticated(self):
        response = self.post(ApiV1DemoUrls.STACKADEMY_ENROLLMENT, enrollment().model_dump(mode="json"), token="wrong")
        self.assertEqual(response.status_code, HTTPStatus.UNAUTHORIZED)

    def test_database_unavailable(self):
        with mock.patch(f"{MODULE}.stackademy_rows", side_effect=stackademy_enrollment.StackademyUnavailableError()):
            response = self.post(ApiV1DemoUrls.STACKADEMY_PROMO_CODE_CHECK, {"answer": "WELCOME10"})
        self.assertEqual(response.status_code, HTTPStatus.SERVICE_UNAVAILABLE)
