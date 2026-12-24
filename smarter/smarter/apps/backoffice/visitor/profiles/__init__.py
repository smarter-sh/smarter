"""
A visitor's profile: how often they liked and disliked each trait of the LLMClient's content, and each value of its.

tools' parameters.

The worker counts a profile again, from the start, after each of the visitor's votes
(:func:`smarter.apps.backoffice.visitor.tasks.profiles.count_visitor_profile`), so that a vote that is changed or withdrawn counts
as it is now. :func:`~smarter.apps.backoffice.visitor.profiles.counting.count_profile` reads the visitor's latest votes, and for each voted answer:

- **its content's traits**: the answer's text, images and charts each have a
  :class:`~smarter.apps.backoffice.visitor.models.ContentDossier`, which is analyzed the first time that a vote needs it (see
  :mod:`smarter.apps.backoffice.visitor.dossiers`). A like counts each of the dossier's labels once as liked, and a dislike once as
  disliked.
- **its tool calls' parameters**: the calls that the LLM made to write the answer, since the person's message. Each
  parameter whose value names a choice, e.g. ``style: watercolor``, ``count: 3`` or ``safe: true``, counts as the trait
  ``tool:<function>:<parameter>``. Free text, such as a search query, says what the person asked for rather than what
  they like, and an id, a date, an email address or a url isn't a taste at all, so :func:`~smarter.apps.backoffice.visitor.profiles.tools.rankable_value` leaves them
  out. The calls of MCP tools count only when the manifest's ``rankedTools`` names them, because an MCP tool may do
  more than fetch content, e.g. place an order, and its owner decides whether its parameters are tastes.

The LLMClient reads the counts into its prompts. See :class:`~smarter.apps.backoffice.visitor.models.VisitorPreference`.

The package's modules:

- :mod:`~smarter.apps.backoffice.visitor.profiles.tools`: which tool parameters are tastes.
- :mod:`~smarter.apps.backoffice.visitor.profiles.threads`: the voted answer, and the tool calls that wrote it.
- :mod:`~smarter.apps.backoffice.visitor.profiles.counter`: the counter of one visitor's likes and dislikes.
- :mod:`~smarter.apps.backoffice.visitor.profiles.counting`: counting a profile from the latest votes, and saving it.
"""

from .counting import count_profile

__all__ = ["count_profile"]
