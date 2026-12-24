"""
Personalization: what a visitor's profile changes in the prompts that answer them.

Once a visitor has a profile (:mod:`smarter.apps.backoffice.visitor.profiles`), each of their prompts uses it in three ways, and
only while the LLMClient's manifest keeps ``spec.config.profile`` on and the person keeps their consent:

- **the system prompt** gets a short summary of what they liked and disliked, and of the tool choices they favored, as
  advice that their own request always overrides. Never during an Interview, whose questions must be the same for
  everyone.
- **image search** shows first the images like those they liked, with about one in five chosen at random, so the
  profile keeps learning.
- **the answer cache** is skipped for their first message, since the answer is meant for them alone.

The package's modules:

- :mod:`~smarter.apps.backoffice.visitor.personalization.context`: the profile, loaded once per prompt and held for it.
- :mod:`~smarter.apps.backoffice.visitor.personalization.summary`: the summary for the system prompt.
- :mod:`~smarter.apps.backoffice.visitor.personalization.images`: the ranking of image search results.
"""

from .context import (
    VisitorProfile,
    current_visitor_profile,
    load_visitor_profile,
    visitor_profile_context,
)
from .images import rank_images
from .summary import profile_summary

__all__ = [
    "VisitorProfile",
    "current_visitor_profile",
    "load_visitor_profile",
    "profile_summary",
    "rank_images",
    "visitor_profile_context",
]
