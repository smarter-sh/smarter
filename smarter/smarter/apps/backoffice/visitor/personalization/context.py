"""
The profile of the visitor whom a prompt is answering, loaded once per prompt, for everything that personalizes it.

A visitor's profile is their :class:`~smarter.apps.backoffice.visitor.models.VisitorPreference` rows, which the worker
counts after each of their votes. Three parts of a prompt read it: the system prompt's summary
(:mod:`~smarter.apps.backoffice.visitor.personalization.summary`), the ranking of image search results
(:mod:`~smarter.apps.backoffice.visitor.personalization.images`), and the answer cache, which a profiled visitor's first
message skips, because the answer is meant for them alone.

The LLMClient api view loads it with :func:`load_visitor_profile`, once, before the prompt runs, and holds it for the
prompt in a context variable with :func:`visitor_profile_context`, as it holds the signed-in user for the tools
(:mod:`smarter.apps.backoffice.llmtool.end_user`). Code that runs while the prompt is answered reads it with
:func:`current_visitor_profile`, without being handed the prompt, which an image search tool never is.

A prompt has no profile when its session names no visitor, when the person withdrew their consent, or when the
LLMClient's owner turned profiles off: a profile that was learned stays unused until profiles are on again.
"""

import contextlib
from collections.abc import Generator
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Optional

from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.backoffice.visitor.models import VisitorPreference
from smarter.apps.frontoffice.llmclient.models import LLMClient


@dataclass(frozen=True)
class Preference:
    """
    How often a visitor liked and disliked one trait's value.

    :ivar trait: The trait, e.g. ``tone``, or a tool's parameter, ``tool:<function>:<parameter>``.
    :ivar value: Its value, e.g. ``warm``.
    :ivar likes: How many of their votes liked content with it.
    :ivar dislikes: How many disliked it.
    """

    trait: str
    value: str
    likes: int
    dislikes: int

    @property
    def net(self) -> int:
        """
        Return how far the visitor leans on the value: its likes minus its dislikes.

        :returns: A positive number for a value that they lean toward, a negative one for a value that they lean away
            from.
        """
        return self.likes - self.dislikes


@dataclass(frozen=True)
class VisitorProfile:
    """
    One visitor's profile, as a prompt reads it.

    :ivar llmclient_id: The id of the visitor's LLMClient, whose dossiers describe its content.
    :ivar visitor_id: The visitor's id.
    :ivar preferences: Their preferences, one per trait and value.
    """

    llmclient_id: int
    visitor_id: int
    preferences: tuple[Preference, ...] = field(default_factory=tuple)

    def is_empty(self) -> bool:
        """
        Return whether the profile has learned nothing yet, as for a visitor who agreed but hasn't voted.

        :returns: True if there are no preferences.
        """
        return not self.preferences

    def net(self, trait: str, value: str) -> int:
        """
        Return how the visitor leans on one trait's value.

        :param trait: The trait.
        :param value: Its value.
        :returns: Likes less dislikes, or 0 for a value that they never voted on.
        """
        for preference in self.preferences:
            if preference.trait == trait and preference.value == value:
                return preference.net
        return 0


_visitor_profile: ContextVar[Optional[VisitorProfile]] = ContextVar("smarter_visitor_profile", default=None)
"""The profile of the visitor whom this thread's prompt is answering, set by :func:`visitor_profile_context`."""


@contextlib.contextmanager
def visitor_profile_context(profile: Optional[VisitorProfile]) -> Generator[None]:
    """
    Hold a visitor's profile for the prompt that runs inside the ``with`` block.

    The previous profile is restored when the block ends, also after an exception. For example:

    .. code-block:: python

        profile = load_visitor_profile(prompt)
        with visitor_profile_context(profile):
            current_visitor_profile()  # profile

    :param profile: The profile, or None for a prompt that profiles nobody.
    :yields: Nothing.
    """
    token = _visitor_profile.set(profile)
    try:
        yield
    finally:
        _visitor_profile.reset(token)


def current_visitor_profile() -> Optional[VisitorProfile]:
    """
    Return the profile of the visitor whom the current prompt is answering.

    :returns: The profile, or None outside a prompt, or for a prompt that profiles nobody.
    """
    return _visitor_profile.get()


def load_visitor_profile(prompt: Optional[Prompt]) -> Optional[VisitorProfile]:
    """
    Load the profile of the visitor whom a chat session names, for its next prompt.

    :param prompt: The chat session.
    :returns: The profile, which may be empty, or None if the session names no visitor, or the LLMClient no longer
        keeps profiles.
    """
    if prompt is None:
        return None
    visitor_id: Optional[int] = prompt.visitor_id  # type: ignore[attr-defined]
    if visitor_id is None:
        return None
    llmclient: LLMClient = prompt.llmclient
    if not llmclient.profiles_visitors:
        return None
    rows = VisitorPreference.objects.filter(visitor_id=visitor_id).values_list("trait", "value", "likes", "dislikes")
    preferences: list[Preference] = []
    for trait, value, likes, dislikes in rows:
        preferences.append(Preference(trait=trait, value=value, likes=likes, dislikes=dislikes))
    profile = VisitorProfile(llmclient_id=llmclient.pk, visitor_id=visitor_id, preferences=tuple(preferences))
    return profile


__all__ = [
    "Preference",
    "VisitorProfile",
    "current_visitor_profile",
    "load_visitor_profile",
    "visitor_profile_context",
]
