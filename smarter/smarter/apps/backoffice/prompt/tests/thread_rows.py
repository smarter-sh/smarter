"""A test helper: give a chat session a thread, as its PromptMessage rows, without running a prompt."""

from collections.abc import Sequence

from cache_results import lazy_cache
from smarter_types.messages import SmarterThreadMessage

from smarter.apps.backoffice.prompt.models import Prompt, PromptMessage
from smarter.apps.backoffice.prompt.thread import (
    length_cache_key,
    role_of_stored,
    stored_message,
)


def store_thread(prompt: Prompt, messages: Sequence[SmarterThreadMessage]) -> None:
    """
    Replace a chat session's thread with these messages, as smarter-worker would have saved them.

    The session's Redis copy is dropped, so that the next read loads the thread from these rows.

    :param prompt: The chat session.
    :param messages: The messages in order.
    """
    PromptMessage.objects.filter(prompt=prompt).delete()
    rows = []
    for sequence, message in enumerate(messages):
        stored = stored_message(message)
        rows.append(PromptMessage(prompt=prompt, sequence=sequence, role=role_of_stored(stored), message=stored))
    PromptMessage.objects.bulk_create(rows)
    lazy_cache.delete(length_cache_key(prompt.pk))
