"""
Run an Interview inside a prompt: a survey, quiz, order, booking or form that an LLMClient holds with each person.

The Interview's own rules (its steps, what follows each answer, grading) are in the app's other packages. The classes
here apply them to one prompt, and each extends the one before it:

- :mod:`~smarter.apps.frontoffice.interview.runner.generation`: the LLM fills in a step whose manifest says
  ``generate``, when the person reaches it.
- :mod:`~smarter.apps.frontoffice.interview.runner.fields`: the typed value of a ``field`` step that has one, an
  address or a date and time.
- :mod:`~smarter.apps.frontoffice.interview.runner.modes`: what each mode adds to a survey's and a quiz's steps, e.g.
  who may start it, and the confirmation of an order or a booking.
- :mod:`~smarter.apps.frontoffice.interview.runner.runner`: runs the Interview, one step per prompt.

The harness, which runs the prompt, imports none of this. It loads :func:`load_runner` by its dotted path, and uses the
:class:`InterviewRunner` that it returns through the
:class:`~smarter.apps.backoffice.harness.base.interviews.PromptInterview` protocol
(ADR-056).
"""

from smarter.apps.backoffice.harness.harness import (
    SmarterHarness,
)

from .runner import InterviewRunner


def load_runner(harness: SmarterHarness) -> InterviewRunner:
    """
    Return the runner of the Interview of a prompt's LLMClient.

    :param harness: The harness that runs the prompt.
    :returns: The runner, which does nothing for an LLMClient without an Interview.
    """
    runner = InterviewRunner(harness)
    return runner


__all__ = ["InterviewRunner", "load_runner"]
