"""
The variants of an LLMClient's A/B test that answer its chat sessions.

An LLMClient's ``spec.config.experiment`` compares the LLMClient as it is, the control, named ``a``, with variants that
change some of its prompt settings: its provider, model, system prompt, temperature and most tokens. In a split
experiment, each new chat session is assigned the control or one variant, by the variants' weights, and keeps it
(:class:`~smarter.apps.backoffice.prompt.models.ExperimentAssignment`). A person who signed in to the application that
embeds the chat, in an authenticated session, gets the same variant in every session, chosen from their per-LLMClient
key. An anonymous person's variant is chosen at random, per session.

A session is assigned when its first message is prompted, before its system prompt is written into its thread. A session
that started before the experiment did is not part of it, and keeps the control's settings.

:func:`session_settings` is the one place that the chat reads the settings that answer a session: the chat view, to pick
the provider, and the harness, for the model and the system prompt.

In a side-by-side experiment, a sample of the LLMClient's answers, the experiment's ``percent``, is paired with a second
answer from one of its variants, chosen at random, to the same thread. The person sees the two, unnamed and in a random
order, and picks the one they prefer, both or neither, or answers that they have no opinion either way, with the
feedback api. The pair is a :class:`~smarter.apps.backoffice.prompt.models.ContentChoice` whose ``experiment`` is set,
and each of whose options names its variant, which the chat never sees. The answer that the person picks is the one that
the thread keeps, and any other answer keeps the control's: see :func:`picked_answers`.

The package's modules:

- :mod:`~smarter.apps.backoffice.prompt.experiments.split`: :func:`assign`, which assigns a session to a split
  experiment's variant.
- :mod:`~smarter.apps.backoffice.prompt.experiments.sessions`: :func:`session_settings`, and the settings that answer a
  session.
- :mod:`~smarter.apps.backoffice.prompt.experiments.side_by_side`: a side-by-side experiment's pairs, and the person's
  picks.
"""

from .sessions import (
    SessionSettings,
    SessionVariant,
    session_settings,
    session_variant,
    settings_of,
)
from .side_by_side import (
    ANSWER_TITLES,
    SIDE_BY_SIDE_QUESTION,
    is_sampled,
    pair_options,
    picked_answers,
    picked_variant,
    save_pick,
    side_by_side_choice,
    side_by_side_experiment,
    side_by_side_variant,
)
from .split import (
    assign,
    choose_variant,
    roll,
)

__all__ = [
    "ANSWER_TITLES",
    "SIDE_BY_SIDE_QUESTION",
    "SessionSettings",
    "SessionVariant",
    "assign",
    "choose_variant",
    "is_sampled",
    "pair_options",
    "picked_answers",
    "picked_variant",
    "roll",
    "save_pick",
    "session_settings",
    "session_variant",
    "settings_of",
    "side_by_side_choice",
    "side_by_side_experiment",
    "side_by_side_variant",
]
