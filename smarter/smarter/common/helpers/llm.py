"""Helpers for LLM prompts."""

import datetime


def get_date_time_string() -> str:
    """
    Return a sentence with the current date and time, for a system prompt.

    :returns: The sentence, e.g. ``The current date/time is Monday, 2026-01-05T09:30:00-0800``, and a newline.
    """
    return f"The current date/time is {datetime.datetime.now().astimezone().strftime('%A, %Y-%m-%dT%H:%M:%S%z')}\n"
