"""
The harness's part of an Interview: a survey, quiz, order, booking or form that an LLMClient holds with each person.

The Interview's own rules (its steps, what follows each answer, grading) are in :mod:`smarter.apps.frontoffice.interview`.
These modules run it inside a prompt, as a chain of mixins, each built on the one before:

- :mod:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.openai.interview.generation`:
  the LLM fills in a step whose manifest says ``generate``, when the person reaches it.
- :mod:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.openai.interview.fields`:
  the typed value of a ``field`` step that has one, an address or a date and time.
- :mod:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.openai.interview.modes`: what
  each mode adds to a survey's and a quiz's steps, e.g. who may start it, and the confirmation of an order or a
  booking.
- :mod:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.openai.interview.interviews`:
  runs the Interview, one step per prompt.

The rest of the harness uses only what this package exports: :class:`InterviewsMixin`, the last of the chain, and
:class:`InterviewTurn`, which each prompt of a run raises with Smarter's reply.
"""

from .interviews import InterviewsMixin, InterviewTurn

__all__ = ["InterviewTurn", "InterviewsMixin"]
