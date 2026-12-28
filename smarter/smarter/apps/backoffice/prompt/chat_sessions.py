"""
Chat sessions: what the Prompt app tells the core apps about them.

A core app can't import this app, and calls these functions as platform services
(:mod:`smarter.apps.core.platform.services`).
"""

from typing import TYPE_CHECKING

from .models import Prompt

if TYPE_CHECKING:
    from smarter.apps.core.account.models import UserProfile


def chat_session_count(user_profile: "UserProfile") -> int:
    """
    Return the number of chat sessions that a user has in an account.

    The sessions are deleted with the user's profile, so the web console shows the number to an administrator who is
    about to remove the user from the account.

    :param user_profile: The user's profile in the account.
    :returns: The number of sessions.
    """
    retval = Prompt.objects.filter(user_profile=user_profile).count()
    return retval


__all__ = ["chat_session_count"]
