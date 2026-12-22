"""Smarter API Interview Manifest Constants."""

from smarter_types import SAMKinds

MANIFEST_KIND = SAMKinds.INTERVIEW.value

END = "end"

CONFIRM_STEP = "smarter_confirm"
"""The name of the step that Smarter adds to confirm an order or a booking, which a manifest's step can't have."""
"""What ``goTo`` names to finish the Interview.

No step may have this name.
"""

DEFAULT_PASSING_SCORE = 70
"""Default percentage of the points that passes a quiz."""
DEFAULT_POINTS = 1
"""Default points of a step that has a right answer."""
DEFAULT_SCALE = 5
"""Default highest number of a rating."""

MAX_STEPS = 200
MAX_OPTIONS = 10
"""The most options of a multiple choice: as many as the chat shows."""
MAX_NAME_LENGTH = 50
MAX_PROMPT_LENGTH = 8000
MAX_OPTION_LENGTH = 2000
"""The longest option of a pair, which the chat shows in full."""
MAX_CHOICE_OPTION_LENGTH = 200
"""The longest option of a multiple choice, which the chat shows on a button."""
MAX_RUBRIC_LENGTH = 4000
MAX_GENERATE_INSTRUCTIONS_LENGTH = 4000
"""The longest instructions with which the LLM fills a step in."""
MAX_QUANTITY = 99
"""The most of one item that an order's step lets the person pick."""
MAX_PRICE = 1_000_000
MAX_PATTERN_LENGTH = 200
MAX_ROUTE_LENGTH = 50
MAX_FIELD_LENGTH = 1000
"""The longest answer to a field step."""
DEFAULT_CURRENCY = "USD"
"""The currency of an order that names none, and has no Catalog."""
DEFAULT_TIMEZONE = "UTC"
"""The time zone in which a datetime field reads the person's answer, when the step names none."""
MAX_TIMEZONE_LENGTH = 64
"""The longest IANA time zone name, with room to spare: the longest today is America/Argentina/ComodRivadavia."""
MAX_POINTS = 100
MAX_SCALE = 10
MAX_ATTEMPTS = 100
MAX_TIME_LIMIT_MINUTES = 1440
