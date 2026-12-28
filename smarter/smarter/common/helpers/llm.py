"""
Text that Smarter adds to the system prompt of an LLM.

A language model knows nothing that happened after its training, including the current date. Without it, the model can't
answer questions such as "What is due next week?", and often assumes a date in the past.
"""

import datetime


def get_date_time_string() -> str:
    """
    Return a sentence that tells a language model the current date and time.

    The harness and the ``LLMClient`` model place it at the beginning of the system prompt. It includes the day of the
    week, which models often calculate incorrectly, and the UTC offset of the server's time zone.

    :returns: The sentence and a newline, e.g. ``The current date/time is Monday, 2026-01-05T09:30:00-0800``.
    """
    return f"The current date/time is {datetime.datetime.now().astimezone().strftime('%A, %Y-%m-%dT%H:%M:%S%z')}\n"
