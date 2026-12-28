"""
What a chat thread says about the run that it started: which LLMClient went to work on what, as it did.

A conversation may start a run, whose LLMClients then work in the background, e.g. App Builder's team. Each time that
one begins, the thread says so: *App Builder Researcher is reading the weather api's documentation*. The notes are made
from the run each time that the thread is displayed, and placed by their time. They are never saved in the thread, whose
messages the running prompt numbers, and never sent to an LLM.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Final

from django.utils.translation import gettext

from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    SmarterThreadMessage,
    note_message,
    sent_at_of,
    with_sent_at,
    with_source,
)
from smarter.common.utils import to_snake_case

from .models import OrchestrationRun, OrchestrationStep, OrchestratorHarness
from .models.orchestrator import OrchestrationStrategy
from .supervisor import plan_of

RUN_NOTE_SOURCE: Final = "team"
"""The ``smarter_source`` of these notes, by which Smarter Chat shows them to everyone, as a line of the conversation."""


ACTIVITIES: Final = {
    "add": "adding",
    "build": "building",
    "check": "checking",
    "compare": "comparing",
    "correct": "correcting",
    "create": "creating",
    "design": "designing",
    "draft": "drafting",
    "find": "finding",
    "fix": "fixing",
    "make": "making",
    "read": "reading",
    "research": "researching",
    "review": "reviewing",
    "revise": "revising",
    "test": "testing",
    "update": "updating",
    "validate": "validating",
    "verify": "verifying",
    "write": "writing",
}
"""What an LLMClient is doing, by the verb with which a planner starts a step's title, whatever it was asked."""


@dataclass(frozen=True)
class Beginning:
    """
    The moment at which an LLMClient started to work on a run.

    Each becomes one line of the conversation: see :func:`run_notes`.
    """

    started_at: datetime
    """When it started, which decides where the line is placed."""

    is_planner: bool
    """Whether the LLMClient is the planner.

    Of its turns in a row, only the first is shown.
    """

    text: str
    """The line, translated, e.g. ``App Builder Researcher is reading the documentation.``."""


def spoken_name(llmclient_name: str) -> str:
    """
    Return an LLMClient's name as people write it.

    :param llmclient_name: The name, e.g. ``app_builder_researcher``.
    :returns: Its words, each with a capital letter, e.g. ``App Builder Researcher``.
    """
    words = to_snake_case(llmclient_name).replace("-", "_").split("_")
    capitalized = [word[:1].upper() + word[1:] for word in words if word]
    return " ".join(capitalized)


def step_text(llmclient_name: str, title: str) -> str:
    """
    Return what the thread says when an assistant begins a step of the plan.

    :param llmclient_name: The assistant's name.
    :param title: The step's title, which the planner is asked to begin with a verb in -ing, e.g.
        ``Writing the Secrets``.
    :returns: The sentence.
    """
    name = spoken_name(llmclient_name)
    title = title.strip().rstrip(".")
    first_word, _, rest = title.partition(" ")
    doing = ACTIVITIES.get(first_word.lower(), first_word.lower())
    if doing.endswith("ing") and rest:
        activity = f"{doing} {rest}"
        return gettext("%(name)s is %(activity)s.") % {"name": name, "activity": activity}
    return gettext("%(name)s is working on this: %(title)s") % {"name": name, "title": title}


def planner_beginnings(run: OrchestrationRun) -> list[Beginning]:
    """
    Return the turns of a run's planner.

    :param run: The run.
    :returns: Its turns, in order.
    """
    steps = OrchestrationStep.objects.filter(run=run, harness__role=OrchestratorHarness.Role.PLANNER)
    beginnings: list[Beginning] = []
    for step in steps.select_related("harness__llmclient").order_by("sequence"):
        name = spoken_name(step.harness.llmclient.name)
        if beginnings:
            text = gettext("%(name)s is reading the results.") % {"name": name}
        else:
            text = gettext("%(name)s is planning the work.") % {"name": name}
        beginnings.append(Beginning(started_at=step.created_at, is_planner=True, text=text))
    return beginnings


def beginnings_of(run: OrchestrationRun) -> list[Beginning]:
    """
    Return every time that an LLMClient of a ``supervisor`` run went to work.

    :param run: The run.
    :returns: Them, in order. Of the planner's turns in a row, e.g. to correct its plan, only the first.
    """
    beginnings = planner_beginnings(run)
    for step in plan_of(run).steps:
        if step.started_at is not None:
            text = step_text(step.llmclient, step.title)
            beginnings.append(Beginning(started_at=step.started_at, is_planner=False, text=text))
    beginnings.sort(key=lambda beginning: beginning.started_at)
    kept: list[Beginning] = []
    for beginning in beginnings:
        is_repeated = bool(kept) and kept[-1].is_planner and beginning.is_planner
        if not is_repeated:
            kept.append(beginning)
    return kept


def run_notes(prompt_id: int) -> list[SmarterThreadMessage]:
    """
    Return the notes of the runs that a conversation started.

    :param prompt_id: The id of the conversation's Prompt.
    :returns: The notes, in order, each with its time.
    """
    runs = OrchestrationRun.objects.filter(
        prompt_id=prompt_id, orchestrator__strategy=OrchestrationStrategy.SUPERVISOR
    ).order_by("pk")
    notes = []
    for run in runs:
        for beginning in beginnings_of(run):
            note = with_source(note_message(beginning.text), RUN_NOTE_SOURCE)
            notes.append(with_sent_at(note, beginning.started_at))
    return notes


def with_run_notes(prompt_id: int, messages: list[SmarterThreadMessage]) -> list[SmarterThreadMessage]:
    """
    Return a conversation with the notes of the runs that it started, each before the first message that is later.

    :param prompt_id: The id of the conversation's Prompt.
    :param messages: The conversation's messages, in order. Those without a time keep their places.
    :returns: Both, in order.
    """
    waiting = run_notes(prompt_id)
    if not waiting:
        return messages
    merged: list[SmarterThreadMessage] = []
    for message in messages:
        sent_at = sent_at_of(message)
        while sent_at is not None and waiting:
            note_sent_at = sent_at_of(waiting[0])
            if note_sent_at is None or note_sent_at >= sent_at:
                break
            merged.append(waiting.pop(0))
        merged.append(message)
    return merged + waiting


__all__ = ["RUN_NOTE_SOURCE", "run_notes", "spoken_name", "step_text", "with_run_notes"]
