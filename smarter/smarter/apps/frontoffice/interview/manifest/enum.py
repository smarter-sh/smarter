"""The enumerations of an Interview manifest: its modes, step types, field formats, and the values of its settings."""

from smarter.lib.manifest.enum import SmarterEnumAbstract


class SAMInterviewMode(SmarterEnumAbstract):
    """
    What an Interview is for.

    - ``survey``: it collects answers. No answer is right or wrong.
    - ``quiz``: it scores the answers, and the person passes or fails.
    - ``order``: the person picks items, with quantities and prices, confirms the total, and the order is submitted.
    - ``booking``: the person picks a time, usually from live availability, confirms it, and it is submitted.
    - ``application``: the person fills in typed fields, such as an email or a date, and the record is submitted.
    - ``triage``: the answers lead to an outcome, an answer for the person and a route for the record.
    - ``attestation``: the person reads a statement, agrees, and signs it with their name, as evidence.
    - ``poll``: each person votes once, and the totals may be shown.
    - ``checklist``: each item passes or fails, a failure has a note, and the run ends with a report of the failures.
    """

    SURVEY = "survey"
    QUIZ = "quiz"
    ORDER = "order"
    BOOKING = "booking"
    APPLICATION = "application"
    TRIAGE = "triage"
    ATTESTATION = "attestation"
    POLL = "poll"
    CHECKLIST = "checklist"


class SAMInterviewStepType(SmarterEnumAbstract):
    """
    What a step of an Interview shows or asks.

    - ``content``: text, images or video to read or watch. It asks nothing.
    - ``pair``: two options, of which the person prefers one, both or neither.
    - ``multipleChoice``: a question with a list of options.
    - ``rating``: a question that is answered with a number, from 1 to ``scale``.
    - ``text``: a question that is answered in the person's own words.
    - ``field``: a typed value, such as an email, a phone number or a date, which Smarter checks.
    - ``check``: an item of a checklist, which passes, fails, or doesn't apply. A failure needs a note.
    - ``outcome``: the end of a triage: an answer for the person, and a route for the record. It asks nothing.
    - ``attest``: a statement that the person agrees to, and signs by writing their full name.
    - ``cart``: an order's cart, which the person fills by chatting with the LLM, from the order's Catalog, until they
      check out.
    """

    CONTENT = "content"
    PAIR = "pair"
    MULTIPLE_CHOICE = "multipleChoice"
    RATING = "rating"
    TEXT = "text"
    FIELD = "field"
    CHECK = "check"
    OUTCOME = "outcome"
    ATTEST = "attest"
    CART = "cart"


class SAMInterviewFieldFormat(SmarterEnumAbstract):
    """
    The format of a ``field`` step's answer, which Smarter checks before it saves it.

    - ``text``: any text, which ``pattern`` may restrict.
    - ``email``: an email address.
    - ``phone``: a phone number: digits, spaces, and the characters + - ( ) and ., with 7 to 15 digits.
    - ``date``: a date, as YYYY-MM-DD.
    - ``number``: a number, which ``min`` and ``max`` may limit.
    - ``url``: an http or https url.
    - ``address``: a postal address, which the LLM sorts into its parts (lines, city, region, postal code and country),
      and of which Smarter requires a first line, a city and a country.
    - ``datetime``: a date and time, as YYYY-MM-DD HH:MM, in the step's ``timezone``.
    """

    TEXT = "text"
    EMAIL = "email"
    PHONE = "phone"
    DATE = "date"
    NUMBER = "number"
    URL = "url"
    ADDRESS = "address"
    DATETIME = "datetime"


class SAMInterviewShowResults(SmarterEnumAbstract):
    """
    When a poll shows its totals to the person who voted.

    - ``afterVote``: as soon as they vote.
    - ``atEnd``: when the poll ends, after its last step.
    - ``never``: only in the Interview's reports.
    """

    AFTER_VOTE = "afterVote"
    AT_END = "atEnd"
    NEVER = "never"


class SAMInterviewCheckResult(SmarterEnumAbstract):
    """
    The answers of a ``check`` step, which its rules can name too.

    - ``pass``: the item passes.
    - ``fail``: it fails, and the person writes a note that says why.
    - ``na``: it doesn't apply.
    """

    PASS = "pass"
    FAIL = "fail"
    NA = "na"


class SAMInterviewShowAnswers(SmarterEnumAbstract):
    """
    When a quiz shows the right answers.

    - ``never``: the person sees only their score.
    - ``afterEach``: after each step.
    - ``atEnd``: with the score, at the end.
    """

    NEVER = "never"
    AFTER_EACH = "afterEach"
    AT_END = "atEnd"


class SAMInterviewCondition(SmarterEnumAbstract):
    """
    The answers that a rule's ``when`` can name, besides a step's own options and ratings.

    - ``correct``: the answer earned all of the step's points.
    - ``incorrect``: it earned fewer.
    - ``both`` and ``neither``: the answers of a pair that prefer no option.
    """

    CORRECT = "correct"
    INCORRECT = "incorrect"
    BOTH = "both"
    NEITHER = "neither"
