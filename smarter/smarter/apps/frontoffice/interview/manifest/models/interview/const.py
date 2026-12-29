"""The defaults and limits of an Interview manifest, and the step names that it reserves."""

from smarter_types import SAMKinds

MANIFEST_KIND = SAMKinds.INTERVIEW.value
"""The ``kind`` of the manifest."""

END = "end"
"""What ``goTo`` names to finish the Interview.

No step may have this name.
"""

CONFIRM_STEP = "smarter_confirm"
"""The name of the step that Smarter adds to confirm an order or a booking, which a manifest's step can't have."""

DEFAULT_PASSING_SCORE = 70
"""Default percentage of the points that passes a quiz."""
DEFAULT_POINTS = 1
"""Default points of a step that has a right answer."""
DEFAULT_SCALE = 5
"""Default highest number of a rating."""

MAX_STEPS = 200
"""The most steps of an Interview."""

MAX_OPTIONS = 10
"""The most options of a multiple choice: as many as the chat shows."""
MAX_NAME_LENGTH = 50
"""The longest name of a step or a Catalog.

The name of a tool may be twice as long.
"""

MAX_PROMPT_LENGTH = 8000
"""The longest question, or text, of a step."""

MAX_OPTION_LENGTH = 2000
"""The longest option of a pair, which the chat shows in full."""
MAX_CHOICE_OPTION_LENGTH = 200
"""The longest option of a multiple choice, which the chat shows on a button."""
MAX_RUBRIC_LENGTH = 4000
"""The longest rubric of a quiz's text step."""

MAX_GENERATE_INSTRUCTIONS_LENGTH = 4000
"""The longest instructions with which the LLM fills a step in."""
MAX_QUANTITY = 99
"""The most of one item that an order's step lets the person pick."""
MAX_PRICE = 1_000_000
"""The highest price of an option."""

MAX_PATTERN_LENGTH = 200
"""The longest regular expression of a field."""

MAX_ROUTE_LENGTH = 50
"""The longest route of a triage's outcome."""

MAX_FIELD_LENGTH = 1000
"""The longest answer to a field step."""
DEFAULT_CURRENCY = "USD"
"""The currency of an order that names none, and has no Catalog."""
DEFAULT_TIMEZONE = "UTC"
"""The time zone in which a datetime field reads the person's answer, when the step names none."""
MAX_TIMEZONE_LENGTH = 64
"""The longest IANA time zone name, with room to spare: the longest today is America/Argentina/ComodRivadavia."""
MAX_POINTS = 100
"""The most points that a step may earn."""

MAX_SCALE = 10
"""The highest number that a rating's scale may have."""

MAX_ATTEMPTS = 100
"""The most attempts that a quiz's ``maxAttempts`` may allow."""

MAX_TIME_LIMIT_MINUTES = 1440
"""The longest time limit of a quiz: a day."""
