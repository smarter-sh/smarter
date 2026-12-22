"""
An Interview's steps, as Pydantic models, found in the order of the manifest or by name.

An :class:`~smarter.apps.frontoffice.interview.models.Interview` saves its steps as JSON, the manifest's own. :func:`steps_of`
reads them back as :class:`~smarter.apps.frontoffice.interview.manifest.models.interview.spec.SAMInterviewSpecStep` models, in
the manifest's order. :func:`step_named` finds one by name, and :func:`first_step` finds the one that a run starts at:
the Interview's ``firstStep``, or the first in the list. :func:`picked_options` turns a person's picks, the numbers of
the options, into the options' texts.
"""

from smarter.apps.frontoffice.interview.manifest.models.interview.spec import (
    SAMInterviewSpecStep,
)
from smarter.apps.frontoffice.interview.models import Interview


def steps_of(interview: Interview) -> list[SAMInterviewSpecStep]:
    """
    Return an Interview's steps, in the order of its manifest.

    :param interview: The Interview.
    :returns: The steps, validated as the manifest's models.
    """
    steps = []
    for stored_step in interview.steps:
        step = SAMInterviewSpecStep.model_validate(stored_step)
        steps.append(step)
    return steps


def step_named(interview: Interview, name: str) -> SAMInterviewSpecStep:
    """
    Return one of an Interview's steps.

    :param interview: The Interview.
    :param name: The step's name.
    :returns: The step.
    :raises KeyError: If the Interview has no such step, e.g. because its manifest changed since the step was asked.
    """
    for step in steps_of(interview):
        if step.name == name:
            return step
    raise KeyError(name)


def first_step(interview: Interview) -> SAMInterviewSpecStep:
    """
    Return the step that an Interview starts with.

    :param interview: The Interview.
    :returns: The step that ``spec.start`` names, or the first one of the list.
    """
    if interview.start:
        return step_named(interview, interview.start)
    steps = steps_of(interview)
    return steps[0]


def picked_options(step: SAMInterviewSpecStep, picks: list[int]) -> list[str]:
    """
    Return the texts of the options that the person picked.

    :param step: A pair or a multiple choice step.
    :param picks: The numbers of the options, from 1.
    :returns: Their texts, in the order of the picks.
    """
    options = step.option_texts
    texts = []
    for number in picks:
        texts.append(options[number - 1])
    return texts


__all__ = ["steps_of", "step_named", "first_step", "picked_options"]
