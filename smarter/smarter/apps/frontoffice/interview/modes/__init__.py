"""
What the modes besides survey and quiz add to a run, as plain logic that reads the run's saved questions and answers.

An Interview's mode decides what a run collects and what happens at its end. An order prices what the person picked
and asks them to confirm it; a booking asks for its details and a confirmation; a triage routes the person to an
outcome; an attestation records who agreed to a statement; a checklist records each check and why one failed; a poll
counts votes; and a field step of any mode checks the person's words against its format. When the run is over, all of
it becomes the run's record, which Smarter saves and sends to the Interview's ``submit.tool``.

Like :mod:`smarter.apps.frontoffice.interview.engine`, this package never calls the LLM.
:class:`~smarter.apps.backoffice.provider.services.text_completion.lib.openai_compatible_harness.interview_modes.InterviewModesMixin`
uses it to run the modes in a chat. Its modules, from the lowest to the one that reads all the others:

- :mod:`~smarter.apps.frontoffice.interview.modes.const`: the words and patterns that read a person's answers.
- :mod:`~smarter.apps.frontoffice.interview.modes.models`: the run's record, as Pydantic models.
- :mod:`~smarter.apps.frontoffice.interview.modes.fields`: the checks of a field's answer, for its format.
- :mod:`~smarter.apps.frontoffice.interview.modes.answers`: the run's last answer to each step, as the record gives them.
- :mod:`~smarter.apps.frontoffice.interview.modes.checklists`: a checklist's checks and failures.
- :mod:`~smarter.apps.frontoffice.interview.modes.attestations`: an attestation's signature.
- :mod:`~smarter.apps.frontoffice.interview.modes.orders`: an order's lines and total, and the confirmation of an order or a
  booking.
- :mod:`~smarter.apps.frontoffice.interview.modes.polls`: a poll's votes and totals.
- :mod:`~smarter.apps.frontoffice.interview.modes.quotes`: what an order's quote tool said it costs.
- :mod:`~smarter.apps.frontoffice.interview.modes.submissions`: what the submit tool said.
- :mod:`~smarter.apps.frontoffice.interview.modes.validations`: what a field's validator said, and its suggestions.
- :mod:`~smarter.apps.frontoffice.interview.modes.record`: the run's record, built from all of the above.

Every public name is imported here too, so that callers import from ``smarter.apps.frontoffice.interview.modes``.
"""

from smarter.apps.frontoffice.interview.manifest.models.interview.const import (
    CONFIRM_STEP,
)
from smarter.apps.frontoffice.interview.modes.answers import (
    latest_answers,
    record_answers,
    record_value,
)
from smarter.apps.frontoffice.interview.modes.attestations import (
    attest_error,
    signature_of,
)
from smarter.apps.frontoffice.interview.modes.checklists import (
    check_answer_from_words,
    check_error,
    check_result,
    failures_of,
    step_types,
)
from smarter.apps.frontoffice.interview.modes.const import (
    ATTEST_MIN_NAME_LENGTH,
    CHANGE,
    CHECK_RESULTS,
    CHECK_WORDS,
    CONFIRM,
    EMAIL_PATTERN,
    PHONE_PATTERN,
    REJECTED,
    SKIP_WORD,
)
from smarter.apps.frontoffice.interview.modes.fields import (
    date_error,
    field_error,
    format_error,
    format_number,
    is_skipped,
    number_error,
    url_error,
)
from smarter.apps.frontoffice.interview.modes.models import (
    InterviewRecord,
    InterviewRecordAnswer,
    InterviewRecordCharge,
    InterviewRecordFailure,
    InterviewRecordModel,
    InterviewRecordModifier,
    InterviewRecordOrder,
    InterviewRecordOrderLine,
    InterviewRecordSignature,
    InterviewRecordSubmission,
)
from smarter.apps.frontoffice.interview.modes.orders import (
    cart_line,
    cart_of,
    confirm_step,
    confirmation_question,
    format_money,
    line_description,
    order_lines,
    order_of,
    order_text,
    price_of,
)
from smarter.apps.frontoffice.interview.modes.polls import (
    has_voted,
    poll_totals,
    poll_totals_text,
    shows_totals,
)
from smarter.apps.frontoffice.interview.modes.quotes import (
    MAX_CHARGES,
    QUOTE_CALL_ID_PREFIX,
    QUOTE_FAILED_TEXT,
    QUOTE_REJECTED_TEXT,
    QUOTED,
    InterviewQuote,
    amount_due,
    charge_of,
    charges_of,
    quote_failed,
    quote_of,
    quoted_order,
    save_quote,
    saved_quote,
    text_of,
)
from smarter.apps.frontoffice.interview.modes.record import (
    run_record,
)
from smarter.apps.frontoffice.interview.modes.submissions import (
    submission_message,
    submission_of,
)
from smarter.apps.frontoffice.interview.modes.validations import (
    FAILED,
    INVALID,
    MAX_SUGGESTIONS,
    SUGGESTIONS,
    SUGGESTIONS_KEY,
    VALID,
    VALIDATION_FAILED_TEXT,
    InterviewValidation,
    failed,
    invalid_result,
    invalid_text,
    json_of,
    picked_suggestion,
    save_suggestions,
    suggestions_result,
    suggestions_text,
    typed_value,
    valid_result,
    validation_arguments,
    validation_of,
    value_text,
)

__all__ = [
    "ATTEST_MIN_NAME_LENGTH",
    "CHANGE",
    "CHECK_RESULTS",
    "CHECK_WORDS",
    "CONFIRM",
    "CONFIRM_STEP",
    "EMAIL_PATTERN",
    "FAILED",
    "INVALID",
    "InterviewQuote",
    "InterviewRecord",
    "InterviewRecordAnswer",
    "InterviewRecordCharge",
    "InterviewRecordFailure",
    "InterviewRecordModel",
    "InterviewRecordModifier",
    "InterviewRecordOrder",
    "InterviewRecordOrderLine",
    "InterviewRecordSignature",
    "InterviewRecordSubmission",
    "InterviewValidation",
    "MAX_CHARGES",
    "MAX_SUGGESTIONS",
    "PHONE_PATTERN",
    "QUOTED",
    "QUOTE_CALL_ID_PREFIX",
    "QUOTE_FAILED_TEXT",
    "QUOTE_REJECTED_TEXT",
    "REJECTED",
    "SKIP_WORD",
    "SUGGESTIONS",
    "SUGGESTIONS_KEY",
    "VALID",
    "VALIDATION_FAILED_TEXT",
    "amount_due",
    "attest_error",
    "cart_line",
    "cart_of",
    "charge_of",
    "charges_of",
    "check_answer_from_words",
    "check_error",
    "check_result",
    "confirm_step",
    "confirmation_question",
    "date_error",
    "failed",
    "failures_of",
    "field_error",
    "format_error",
    "format_money",
    "format_number",
    "has_voted",
    "invalid_result",
    "invalid_text",
    "is_skipped",
    "json_of",
    "latest_answers",
    "line_description",
    "number_error",
    "order_lines",
    "order_of",
    "order_text",
    "picked_suggestion",
    "poll_totals",
    "poll_totals_text",
    "price_of",
    "quote_failed",
    "quote_of",
    "quoted_order",
    "record_answers",
    "record_value",
    "run_record",
    "save_quote",
    "save_suggestions",
    "saved_quote",
    "shows_totals",
    "signature_of",
    "step_types",
    "submission_message",
    "submission_of",
    "suggestions_result",
    "suggestions_text",
    "text_of",
    "typed_value",
    "url_error",
    "valid_result",
    "validation_arguments",
    "validation_of",
    "value_text",
]
