# pylint: disable=W0613,C0115
"""Signals for prompt app."""

from django.dispatch import Signal

# chat completion (aka text completion) signals

# prompt signals
prompt_session_invoked = Signal()
prompt_config_invoked = Signal()

platform_turn_changed = Signal()
"""
Signal sent when a prompt that the platform itself sent starts or ends in a chat session.

E.g. App Builder's, to report what its team did.

Arguments:
    session_id (int): The id of the session's Prompt.
    is_answering (bool): True when it starts, False when it has ended.

Example::

    platform_turn_changed.send(sender=answering, session_id=session_id, is_answering=True)
"""
