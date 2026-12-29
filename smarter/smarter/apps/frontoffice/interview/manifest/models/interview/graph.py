"""
The paths through the steps of an Interview.

A manifest's steps are a directed graph: each step leads to the steps that its rules name, and to the
following step of the list. These functions find what would break an Interview: a loop, which never
finishes, and a step that no path leads to.
"""

from typing import TYPE_CHECKING

from smarter.apps.frontoffice.interview.manifest.enum import SAMInterviewCondition

from .const import END

if TYPE_CHECKING:
    from .spec import SAMInterviewSpecStep

StepGraph = dict[str, list[str]]
"""The names of the steps that may come right after each step, by its name.

``end`` is left out.
"""


def every_answer_has_a_rule(step: "SAMInterviewSpecStep") -> bool:
    """
    Return whether the step's rules decide what follows each answer, so that the list's order never does.

    :param step: The step.
    :returns: True if a rule has no ``when``, or if the rules together name every answer.
    """
    named_answers: set[str] = set()
    for rule in step.next:
        if rule.when is None:
            return True
        named_answers.update(rule.when)

    right_or_wrong = {SAMInterviewCondition.CORRECT.value, SAMInterviewCondition.INCORRECT.value}
    if right_or_wrong <= named_answers:
        return True
    if step.allowOther:
        return False
    answers = set(step.possible_answers()) - right_or_wrong
    return bool(answers) and answers <= named_answers


def following_steps(steps: list["SAMInterviewSpecStep"]) -> StepGraph:
    """
    Return the steps that may come right after each step.

    :param steps: The steps, in the order of the manifest, with unique names.
    :returns: The names of the following steps, by the step's name.
    """
    following: StepGraph = {}
    for position, step in enumerate(steps):
        names = [rule.goTo for rule in step.next if rule.goTo != END]
        is_last = position == len(steps) - 1
        if not is_last and not every_answer_has_a_rule(step):
            names.append(steps[position + 1].name)
        following[step.name] = names
    return following


def reachable_steps(following: StepGraph, start: str) -> set[str]:
    """
    Return the steps that some path from the first step leads to.

    :param following: The steps that may come after each step.
    :param start: The name of the first step.
    :returns: Their names, the first step's included.
    """
    reachable: set[str] = set()
    waiting = [start]
    while waiting:
        name = waiting.pop()
        if name in reachable:
            continue
        reachable.add(name)
        waiting.extend(following[name])
    return reachable


def find_loop(following: StepGraph) -> list[str]:
    """
    Return the first path that leads back to a step that it has passed.

    It removes the steps that lead nowhere, again and again. Each step that remains leads to another one that remains,
    so following them from any of these must come back to a step that it has passed.

    :param following: The steps that may come after each step.
    :returns: The names of the loop's steps, the first one also last, e.g. ``["a", "b", "a"]``, or an empty list.
    """
    remaining = dict(following)
    while True:
        finished = []
        for name, next_names in remaining.items():
            if not any(next_name in remaining for next_name in next_names):
                finished.append(name)
        if not finished:
            break
        for name in finished:
            del remaining[name]
    if not remaining:
        return []

    path: list[str] = []
    name = next(iter(remaining))
    while name not in path:
        path.append(name)
        name = next(next_name for next_name in remaining[name] if next_name in remaining)
    loop = path[path.index(name) :]
    loop.append(name)
    return loop
