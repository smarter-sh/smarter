"""
The rules that run an Interview: which step comes first, what an answer earns, and which step follows it.

Smarter runs an Interview itself, step by step, without the LLM. The LLM only grades the answers to a quiz's ``text``
steps against their rubric, which :mod:`smarter.apps.frontoffice.interview.llm.grading` does. Everything here is plain logic over an
:class:`~smarter.apps.frontoffice.interview.models.Interview`'s steps, with no database access, so that it is easy to test.

Its modules:

- :mod:`~smarter.apps.frontoffice.interview.engine.lookups`: the steps, in order or by name.
- :mod:`~smarter.apps.frontoffice.interview.engine.outcomes`: what an answer earns.
- :mod:`~smarter.apps.frontoffice.interview.engine.rules`: which step follows an answer.
- :mod:`~smarter.apps.frontoffice.interview.engine.notes`: the notes that tell the prompt engineer what the run did, which the
  harness adds to the thread at each of these decisions.

The public names of the first three are imported here too, so that callers import from
``smarter.apps.frontoffice.interview.engine``. The notes are imported from :mod:`smarter.apps.frontoffice.interview.engine.notes` itself,
because they read :mod:`smarter.apps.frontoffice.interview.steps`, which reads this package.
"""

from smarter.apps.frontoffice.interview.engine.lookups import (
    first_step,
    picked_options,
    step_named,
    steps_of,
)
from smarter.apps.frontoffice.interview.engine.outcomes import (
    Outcome,
    add_correctness,
    choice_outcome,
    graded_outcome,
    passed,
    rating_outcome,
)
from smarter.apps.frontoffice.interview.engine.rules import (
    matching_rule,
    next_step_name,
)

__all__ = [
    "Outcome",
    "add_correctness",
    "choice_outcome",
    "first_step",
    "graded_outcome",
    "matching_rule",
    "next_step_name",
    "passed",
    "picked_options",
    "rating_outcome",
    "step_named",
    "steps_of",
]
