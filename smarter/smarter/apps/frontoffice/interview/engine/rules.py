"""
Which step follows an answer.

A step's ``next`` is a list of rules. Each rule names the outcomes that it matches, in ``when``, and the step that it
leads to, in ``goTo``. :func:`matching_rule` finds the first rule that matches an answer's
:class:`~smarter.apps.frontoffice.interview.engine.outcomes.Outcome`, and :func:`next_step_name` returns the step that it names,
or, when no rule matches, the step after this one in the manifest, or ``end`` after the last. The first matching rule
decides, so a manifest lists its rules from the most particular to the most general.
"""

from typing import Optional

from smarter.apps.frontoffice.interview.engine.lookups import steps_of
from smarter.apps.frontoffice.interview.engine.outcomes import Outcome
from smarter.apps.frontoffice.interview.manifest.models.interview.const import (
    END,
)
from smarter.apps.frontoffice.interview.manifest.models.interview.spec import (
    SAMInterviewSpecRule,
    SAMInterviewSpecStep,
)
from smarter.apps.frontoffice.interview.models import Interview


def matching_rule(step: SAMInterviewSpecStep, outcome: Outcome) -> Optional[SAMInterviewSpecRule]:
    """
    Return the first of a step's rules that matches an answer.

    :param step: The step that was answered.
    :param outcome: What the answer means.
    :returns: The rule, or None if none matches.
    """
    for rule in step.next:
        if rule.when is None:
            return rule
        for answer in outcome.answers:
            if answer in rule.when:
                return rule
    return None


def next_step_name(interview: Interview, step: SAMInterviewSpecStep, outcome: Outcome) -> str:
    """
    Return the name of the step that follows an answer.

    The first of the step's rules that matches the answer decides: a rule without ``when`` matches every answer, and a
    rule with one matches an answer that it names. Without a rule that matches, the following step of the list comes
    next, and the last step of the list finishes the Interview.

    :param interview: The Interview.
    :param step: The step that was answered.
    :param outcome: What the answer means.
    :returns: The next step's name, or ``end``.
    """
    rule = matching_rule(step, outcome)
    if rule is not None:
        return rule.goTo
    names = [each.name for each in steps_of(interview)]
    position = names.index(step.name)
    is_last = position == len(names) - 1
    if is_last:
        return END
    return names[position + 1]


__all__ = ["matching_rule", "next_step_name"]
