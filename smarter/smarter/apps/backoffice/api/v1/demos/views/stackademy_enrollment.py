"""
The tools of Stackademy's enrollment Interview, under ``/api/v1/demos/stackademy/``.

Stackademy, https://github.com/smarter-sh/stackademy, is a fictional online code academy. Its enrollment Interview sells
its courses from a Catalog, and calls three tools, each an ApiPlugin that POSTs to one of these endpoints:

- ``promo-codes/check/``, the ``validator.tool`` of its promo code field, answers with the validator protocol:
  ``valid``, ``invalid``, or ``suggestions`` for a code that is nearly one.
- ``enrollments/quote/``, its ``quote.tool``, prices the order: the promo code's discount, and the sales tax of the
  billing address.
- ``enrollments/``, its ``submit.tool``, accepts the record with a confirmation number.

They read the promotions and the taxes from the ``stackademy`` database, through the Smarter account's SqlConnection
named :data:`~smarter.apps.backoffice.api.v1.demos.const.STACKADEMY_WEB_CONNECTION_NAME`, as its read-only
``stackademy_web`` user. They never write: an enrollment is a demonstration, and nothing is charged or reserved. Each
request must send the Stackademy password as a bearer token, as the course catalogue's do.
"""

import difflib
import hashlib
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal, Optional

from cache_results import cache_results
from django.utils import timezone
from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationError
from rest_framework import status
from rest_framework.exceptions import APIException, ParseError
from rest_framework.request import Request
from rest_framework.response import Response

from smarter.apps.backoffice.api.v1.demos.const import STACKADEMY_WEB_CONNECTION_NAME
from smarter.apps.backoffice.connection.models import SqlConnection
from smarter.apps.core.account.caching import smarter_cached_objects
from smarter.apps.core.platform.api.helpers import SmarterUnauthenticatedAPIView
from smarter.apps.frontoffice.interview.formats import InterviewAddress
from smarter.apps.frontoffice.interview.modes import (
    SKIP_WORD,
    InterviewQuote,
    InterviewRecord,
    InterviewRecordAnswer,
    InterviewRecordCharge,
    InterviewValidation,
)
from smarter.lib import json, logging
from smarter.lib.typing import SmarterDictType

from .stackademy import (
    HasStackademyBearerToken,
    StackademyBearerAuthentication,
)

logger = logging.getSmarterLogger(__name__)

PROMO_CODE_STEP = "promo_code"
"""The name of the enrollment Interview's promo code field, whose answer the quote reads."""

BILLING_ADDRESS_STEP = "billing_address"
"""The name of the enrollment Interview's billing address field, whose country and region decide the tax."""

CURRENCY = "USD"
"""The currency of Stackademy's Catalog, the only one that the quote prices."""

CONFIRMATION_PREFIX = "STK-"
"""The start of every confirmation number, e.g. STK-4F2A9C1E."""

ROWS_TIMEOUT = 60
"""How long the promotions and the taxes are cached, in seconds: they change rarely, and a tool is called often."""

CENT = Decimal("0.01")
"""The smallest amount of money, to which every charge is rounded."""

StackademyTable = Literal["promo_codes", "tax_rates"]
"""The tables that these endpoints read."""

STACKADEMY_QUERIES: dict[str, str] = {
    "promo_codes": "SELECT code, percent_off, valid_from, valid_to FROM promo_codes;",
    "tax_rates": "SELECT country, region, region_name, tax_name, percent FROM tax_rates;",
}
"""The one query of each table: fixed text, which no request's words ever reach."""


class StackademyUnavailableError(APIException):
    """
    The ``stackademy`` database can't be read, so the request is answered with a 503.

    It is raised when the Smarter account has no SqlConnection to the database, i.e. the platform hasn't loaded the
    Stackademy project, or when a query fails. The reason is logged, and the response has only a general message.
    """

    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    default_detail = "Stackademy's database is not available."
    default_code = "stackademy_unavailable"


class StackademyPromoCode(BaseModel):
    """
    A promotion: a row of the ``promo_codes`` table.

    It may be used from :attr:`valid_from` to :attr:`valid_to`, both days included. See :func:`check_promo_code`.
    """

    model_config = ConfigDict(extra="ignore")

    code: str = Field(..., description="The code, in capitals, e.g. WELCOME10.")
    percent_off: int = Field(..., description="The discount on the courses, in percent.")
    valid_from: date = Field(..., description="The first day on which it may be used.")
    valid_to: date = Field(..., description="The last day on which it may be used.")


class StackademyTaxRate(BaseModel):
    """
    The sales tax on online courses in one place: a row of the ``tax_rates`` table.

    A row with a :attr:`region` applies to that region, and one without applies to the rest of its country. See
    :func:`tax_rate_of`.
    """

    model_config = ConfigDict(extra="ignore")

    country: str = Field(..., description="The country's two-letter ISO 3166-1 code.")
    region: str = Field(..., description="The region's code, e.g. ON, or empty for the whole country.")
    region_name: str = Field(..., description="The region's name, e.g. Ontario, or empty for the whole country.")
    tax_name: str = Field(..., description="The tax, as a receipt names it, e.g. HST.")
    percent: Decimal = Field(..., description="The rate, in percent.")


class StackademyValidationArguments(BaseModel):
    """
    The body of a promo code check: the arguments that an Interview sends to a field's ``validator.tool``.

    :func:`~smarter.apps.frontoffice.interview.modes.validations.validation_arguments` builds them. The check reads only
    :attr:`answer`. Any other key is ignored.
    """

    model_config = ConfigDict(extra="ignore")

    step: str = Field(default="", description="The field's name.")
    question: str = Field(default="", description="The field's question.")
    answer: str = Field(..., description="What the person wrote.")
    value: JsonValue = Field(default=None, description="Its typed value, if Smarter read one.")


class StackademySubmission(BaseModel):
    """
    The response of the enrollment Interview's ``submit.tool``: whether the enrollment was accepted.

    An accepted enrollment has a :attr:`confirmation` number and a :attr:`message`, and a rejected one a :attr:`reason`.
    """

    status: Literal["accepted", "rejected"] = Field(..., description="accepted, or rejected.")
    confirmation: str = Field(default="", description="The enrollment's confirmation number, e.g. STK-4F2A9C1E.")
    message: str = Field(default="", description="What the person reads.")
    reason: str = Field(default="", description="Why the record was rejected, if it was.")


def stackademy_connection() -> SqlConnection:
    """
    Return the Smarter account's SqlConnection to the ``stackademy`` database, as ``stackademy_web``.

    :returns: The connection.
    :raises StackademyUnavailableError: If the Smarter account has no such connection.
    """
    # not cached: a lookup before load_from_github creates the connection must not be remembered.
    connection = SqlConnection.objects.filter(
        name=STACKADEMY_WEB_CONNECTION_NAME, user_profile__account=smarter_cached_objects.smarter_account
    ).first()
    if connection is None:
        logger.error(
            "the Smarter account has no SqlConnection %s. "
            "Run manage.py load_from_github --url https://github.com/smarter-sh/stackademy --account_number %s.",
            STACKADEMY_WEB_CONNECTION_NAME,
            smarter_cached_objects.smarter_account.account_number,
        )
        raise StackademyUnavailableError()
    return connection


@cache_results(ROWS_TIMEOUT)
def stackademy_rows(table: StackademyTable) -> list[SmarterDictType]:
    """
    Read every row of one of the tables that these endpoints use.

    The tables are small, a few rows each, so a request reads one whole, and the person's words never reach the SQL.
    A failure raises, so that it is never cached.

    :param table: The table.
    :returns: Its rows, keyed by column.
    :raises StackademyUnavailableError: If the connection doesn't exist, or the query fails.
    """
    connection = stackademy_connection()
    query = STACKADEMY_QUERIES[table]
    result = connection.execute_query(query)
    # execute_query() returns the rows as a JSON string, or False when the query failed.
    if not isinstance(result, str):
        logger.error("could not read stackademy.%s through the SqlConnection %s.", table, connection.name)
        raise StackademyUnavailableError()
    rows = json.loads(result)
    return rows


def promo_codes() -> list[StackademyPromoCode]:
    """
    Return Stackademy's promotions.

    :returns: Each promo code.
    :raises StackademyUnavailableError: If the database can't be read.
    """
    rows = stackademy_rows("promo_codes")
    codes = [StackademyPromoCode.model_validate(row) for row in rows]
    return codes


def tax_rates() -> list[StackademyTaxRate]:
    """
    Return the sales taxes on Stackademy's courses.

    :returns: Each place's tax.
    :raises StackademyUnavailableError: If the database can't be read.
    """
    rows = stackademy_rows("tax_rates")
    rates = [StackademyTaxRate.model_validate(row) for row in rows]
    return rates


def normalized_code(text: str) -> str:
    """
    Return a promo code as Stackademy writes it, in capitals and without spaces.

    :param text: What the person wrote, e.g. ``welcome 10``.
    :returns: The code, e.g. ``WELCOME10``.
    """
    without_spaces = "".join(text.split())
    code = without_spaces.upper()
    return code


def check_promo_code(answer: str, codes: list[StackademyPromoCode], today: date) -> InterviewValidation:
    """
    Check a promo code, with the validator protocol.

    :param answer: What the person wrote.
    :param codes: Stackademy's promotions.
    :param today: The day of the enrollment.
    :returns: ``valid``, with the code as Stackademy writes it; ``invalid``, for a code that has expired, hasn't
        started or doesn't exist; or ``suggestions``, the codes in use that are nearly the one written.
    """
    code = normalized_code(answer)
    by_code = {promo_code.code: promo_code for promo_code in codes}
    promo_code = by_code.get(code)
    if promo_code is None:
        in_use = [candidate.code for candidate in codes if candidate.valid_from <= today <= candidate.valid_to]
        # get_close_matches() returns the codes most like this one, e.g. WELCOME10 for WELCOM10.
        close = difflib.get_close_matches(code, in_use, n=3, cutoff=0.6)
        if close:
            return InterviewValidation(
                status="suggestions", reason=f"There is no promo code {code}.", suggestions=list(close)
            )
        return InterviewValidation(status="invalid", reason=f"There is no promo code {code}.")
    if today > promo_code.valid_to:
        reason = f"The promo code {code} expired on {promo_code.valid_to.isoformat()}."
        return InterviewValidation(status="invalid", reason=reason)
    if today < promo_code.valid_from:
        reason = f"The promo code {code} starts on {promo_code.valid_from.isoformat()}."
        return InterviewValidation(status="invalid", reason=reason)
    return InterviewValidation(status="valid", value=code)


def answer_of(record: InterviewRecord, step: str) -> Optional[InterviewRecordAnswer]:
    """
    Return a record's answer to one step.

    :param record: The record.
    :param step: The step's name.
    :returns: The answer, or None for a step that the person skipped or never reached.
    """
    for answer in record.answers:
        if answer.step == step:
            return answer
    return None


def promo_code_of(record: InterviewRecord) -> str:
    """
    Return the promo code that an enrollment names.

    :param record: The enrollment's record.
    :returns: The code, as Stackademy writes it, or empty when the person skipped the field.
    """
    answer = answer_of(record, PROMO_CODE_STEP)
    if answer is None:
        return ""
    # a skipped field keeps the word that skipped it, e.g. skip, and no value.
    skipped_words = ("", SKIP_WORD)
    if answer.value is None and answer.other.strip().casefold() in skipped_words:
        return ""
    text = answer.other
    if isinstance(answer.value, str):
        text = answer.value
    code = normalized_code(text)
    return code


def tax_rate_of(address: InterviewAddress, rates: list[StackademyTaxRate]) -> Optional[StackademyTaxRate]:
    """
    Return the sales tax at an address: its region's, or else its country's.

    :param address: The billing address.
    :param rates: The sales taxes.
    :returns: The tax, or None in a place that charges none on online courses.
    """
    country = address.country.upper()
    region = address.region.strip().lower()
    countrywide = None
    for rate in rates:
        if rate.country != country:
            continue
        if not rate.region:
            countrywide = rate
            continue
        if region in (rate.region.lower(), rate.region_name.lower()):
            return rate
    return countrywide


def cents(amount: Decimal) -> Decimal:
    """
    Round an amount to the cent, with halves rounded up, as a receipt does.

    :param amount: The amount.
    :returns: The rounded amount.
    """
    rounded = amount.quantize(CENT, rounding=ROUND_HALF_UP)
    return rounded


def percent_text(percent: Decimal) -> str:
    """
    Write a rate without trailing zeros, e.g. 13 for 13.00, or 14.98.

    :param percent: The rate.
    :returns: The rate, as a receipt writes it.
    """
    text = f"{percent:f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


def quote_enrollment(
    record: InterviewRecord, codes: list[StackademyPromoCode], rates: list[StackademyTaxRate], today: date
) -> InterviewQuote:
    """
    Price an enrollment, with the quote protocol: the promo code's discount, then the sales tax on the rest.

    :param record: The enrollment's record, without charges.
    :param codes: Stackademy's promotions.
    :param rates: The sales taxes.
    :param today: The day of the enrollment.
    :returns: ``quoted``, with the charges; or ``rejected``, for an empty cart, another currency, or a promo code
        that isn't valid today.
    """
    order = record.order
    if order is None or not order.lines:
        return InterviewQuote(status="rejected", reason="The cart has no courses.")
    if order.currency != CURRENCY:
        return InterviewQuote(status="rejected", reason=f"Stackademy prices its courses in {CURRENCY}.")
    charges: list[InterviewRecordCharge] = []
    taxable = order.total
    code = promo_code_of(record)
    if code:
        validation = check_promo_code(code, codes, today)
        if validation.status != "valid":
            return InterviewQuote(status="rejected", reason=validation.reason or f"The promo code {code} isn't valid.")
        by_code = {candidate.code: candidate for candidate in codes}
        promo_code = by_code[code]
        discount = cents(order.total * promo_code.percent_off / 100)
        label = f"Promo code {code}, {promo_code.percent_off}% off"
        charges.append(InterviewRecordCharge(label=label, amount=-discount))
        taxable = order.total - discount
    answer = answer_of(record, BILLING_ADDRESS_STEP)
    if answer is not None and isinstance(answer.value, InterviewAddress):
        rate = tax_rate_of(answer.value, rates)
        if rate is not None:
            tax = cents(taxable * rate.percent / 100)
            place = rate.region_name or rate.country
            label = f"{rate.tax_name} {percent_text(rate.percent)}% ({place})"
            charges.append(InterviewRecordCharge(label=label, amount=tax))
    message = "Tuition is due when you enroll. Prices are in US dollars."
    return InterviewQuote(status="quoted", charges=charges, message=message)


def confirmation_of(record: InterviewRecord) -> str:
    """
    Return an enrollment's confirmation number, the same each time that the same record is sent.

    :param record: The record.
    :returns: E.g. ``STK-4F2A9C1E``.
    """
    text = json.dumps(record.model_dump(mode="json"), sort_keys=True)
    digest = hashlib.sha256(text.encode()).hexdigest()
    confirmation = CONFIRMATION_PREFIX + digest[:8].upper()
    return confirmation


def submit_enrollment(record: InterviewRecord) -> StackademySubmission:
    """
    Accept an enrollment, without writing it anywhere.

    :param record: The enrollment's record, with its quote's charges.
    :returns: ``accepted``, with a confirmation number, or ``rejected`` for an empty cart.
    """
    order = record.order
    if order is None or not order.lines:
        return StackademySubmission(status="rejected", reason="The cart has no courses.")
    confirmation = confirmation_of(record)
    message = (
        f"You're enrolled. Your confirmation number is {confirmation}. This is a demonstration: "
        "nothing was charged, and no seat was reserved."
    )
    return StackademySubmission(status="accepted", confirmation=confirmation, message=message)


def record_of(request: Request) -> InterviewRecord:
    """
    Read an Interview's record from a request's body.

    :param request: The request.
    :returns: The record.
    :raises ParseError: If the body isn't a record.
    """
    try:
        record = InterviewRecord.model_validate(request.data)
    except ValidationError as e:
        raise ParseError(f"The body is not an Interview's record: {e.error_count()} errors.") from e
    return record


class StackademyPromoCodeCheckView(SmarterUnauthenticatedAPIView):
    """
    Check a promo code: the ``validator.tool`` of the enrollment Interview's promo code field.

    A ``POST`` sends the validator's arguments, ``{step, question, answer, value}``, and gets its result,
    ``{status, reason, value, suggestions}``.
    """

    authentication_classes = [StackademyBearerAuthentication]
    permission_classes = [HasStackademyBearerToken]

    def post(self, request: Request, *args, **kwargs):
        """
        Check the promo code in the body's ``answer``, against the promotions that are valid today.

        :param request: The request, whose body is a :class:`StackademyValidationArguments`.
        :returns: The :class:`~smarter.apps.frontoffice.interview.modes.InterviewValidation`, always with a 200: an
            invalid code is a result, not an error.
        :raises ParseError: If the body has no answer.
        :raises StackademyUnavailableError: If the promotions can't be read.
        """
        try:
            arguments = StackademyValidationArguments.model_validate(request.data)
        except ValidationError as e:
            raise ParseError("The body needs an answer.") from e
        validation = check_promo_code(arguments.answer, promo_codes(), timezone.localdate())
        logger.info("checked a promo code: %s.", validation.status)
        return Response(validation.model_dump(mode="json"), status=status.HTTP_200_OK)


class StackademyEnrollmentQuoteView(SmarterUnauthenticatedAPIView):
    """
    Price an enrollment: the enrollment Interview's ``quote.tool``.

    A ``POST`` sends the run's record, and gets the quote, ``{status, charges, message, reason}``.
    """

    authentication_classes = [StackademyBearerAuthentication]
    permission_classes = [HasStackademyBearerToken]

    def post(self, request: Request, *args, **kwargs):
        """
        Price the order in the body's record.

        :param request: The request, whose body is an
            :class:`~smarter.apps.frontoffice.interview.modes.InterviewRecord`.
        :returns: The :class:`~smarter.apps.frontoffice.interview.modes.InterviewQuote`: see :func:`quote_enrollment`.
        :raises ParseError: If the body isn't a record.
        :raises StackademyUnavailableError: If the promotions or the taxes can't be read.
        """
        record = record_of(request)
        quote = quote_enrollment(record, promo_codes(), tax_rates(), timezone.localdate())
        logger.info("quoted run %s: %s, with %s charges.", record.run, quote.status, len(quote.charges))
        return Response(quote.model_dump(mode="json"), status=status.HTTP_200_OK)


class StackademyEnrollmentView(SmarterUnauthenticatedAPIView):
    """
    Accept an enrollment: the enrollment Interview's ``submit.tool``.

    A ``POST`` sends the run's record, and gets a confirmation number. Nothing is written.
    """

    authentication_classes = [StackademyBearerAuthentication]
    permission_classes = [HasStackademyBearerToken]

    def post(self, request: Request, *args, **kwargs):
        """
        Accept the enrollment in the body's record, without saving it.

        :param request: The request, whose body is an
            :class:`~smarter.apps.frontoffice.interview.modes.InterviewRecord`.
        :returns: The :class:`StackademySubmission`: see :func:`submit_enrollment`.
        :raises ParseError: If the body isn't a record.
        """
        record = record_of(request)
        submission = submit_enrollment(record)
        logger.info("enrollment of run %s: %s.", record.run, submission.status)
        return Response(submission.model_dump(mode="json"), status=status.HTTP_200_OK)


__all__ = [
    "StackademyEnrollmentQuoteView",
    "StackademyEnrollmentView",
    "StackademyPromoCodeCheckView",
]
