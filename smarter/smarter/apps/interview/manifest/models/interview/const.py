"""Smarter API Interview Manifest Constants."""

from smarter_types import SAMKinds

MANIFEST_KIND = SAMKinds.INTERVIEW.value

END = "end"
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
MAX_OPTIONS = 20
MAX_NAME_LENGTH = 50
MAX_PROMPT_LENGTH = 8000
MAX_OPTION_LENGTH = 2000
MAX_RUBRIC_LENGTH = 4000
MAX_POINTS = 100
MAX_SCALE = 10
MAX_ATTEMPTS = 100
MAX_TIME_LIMIT_MINUTES = 1440
