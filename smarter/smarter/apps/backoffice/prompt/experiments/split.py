"""
The assignment of a chat session to a variant of a split experiment, by the variants' weights.

:func:`assign` decides once per session, and records the decision as an
:class:`~smarter.apps.backoffice.prompt.models.ExperimentAssignment`. A signed-in person gets the same variant in each
of their sessions, because :func:`roll` derives the choice from their key.
"""

import hashlib
import secrets
from typing import Optional

from django.db import IntegrityError, transaction

from smarter.apps.backoffice.prompt.models import (
    ExperimentAssignment,
    Prompt,
)
from smarter.apps.backoffice.prompt.thread import load_thread
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.experiment import (
    CONTROL_VARIANT,
    TOTAL_WEIGHT,
    SAMLLMClientSpecConfigExperiment,
)
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROMPT_LOGGING])


def roll(experiment: SAMLLMClientSpecConfigExperiment, end_user: str) -> int:
    """
    Return a number from 0 to 99 that chooses a session's variant.

    :param experiment: The experiment.
    :param end_user: The per-LLMClient key of the person in an authenticated session, or empty for an anonymous one.
    :returns: For an authenticated person, a number that their key and the experiment's name decide, so that each of
        their sessions gets the same variant, and a new experiment may give them another. For an anonymous one, a
        random number.
    """
    if not end_user:
        number = secrets.randbelow(TOTAL_WEIGHT)
        return number
    seed = f"{experiment.name}:{end_user}".encode()
    digest = hashlib.sha256(seed).hexdigest()
    number = int(digest, 16) % TOTAL_WEIGHT
    return number


def choose_variant(experiment: SAMLLMClientSpecConfigExperiment, number: int) -> str:
    """
    Return the variant that a number from 0 to 99 chooses, by the weights.

    The control takes the first numbers, as many as its weight, and each variant the next ones, in the manifest's
    order. With variants b, of weight 30, and c, of weight 20, 0 to 49 are a, 50 to 79 are b and 80 to 99 are c.

    :param experiment: A split experiment.
    :param number: The number.
    :returns: ``a``, or a variant's name.
    """
    upper = experiment.control_weight()
    if number < upper:
        return CONTROL_VARIANT
    for variant in experiment.variants:
        upper += variant.weight or 0
        if number < upper:
            return variant.name
    # the weights add up to 100, so a number from 0 to 99 always falls in one: this is for a number out of range.
    return CONTROL_VARIANT


def has_started(prompt: Prompt) -> bool:
    """
    Return whether a chat session has already been prompted.

    :param prompt: The chat session.
    :returns: True if its thread has a message, which it has from its first prompt.
    """
    thread = load_thread(prompt.pk)
    started = len(thread) > 0
    return started


def assign(prompt: Prompt, experiment: SAMLLMClientSpecConfigExperiment) -> Optional[str]:
    """
    Return the variant that answers a chat session in a split experiment, assigning one to a new session.

    :param prompt: The chat session.
    :param experiment: Its LLMClient's split experiment.
    :returns: The variant's name, or None for a session that started before the experiment, which is not part of it.
    """
    assignment = ExperimentAssignment.objects.filter(prompt=prompt, experiment=experiment.name).first()
    if assignment is not None:
        return assignment.variant
    if has_started(prompt):
        return None
    number = roll(experiment, prompt.end_user)
    variant = choose_variant(experiment, number)
    try:
        # a savepoint, so that a session that two requests assign at once doesn't break the caller's transaction.
        with transaction.atomic():
            ExperimentAssignment.objects.create(prompt=prompt, experiment=experiment.name, variant=variant)
    except IntegrityError:
        # another request assigned it first: its variant is the session's.
        assignment = ExperimentAssignment.objects.get(prompt=prompt, experiment=experiment.name)
        return assignment.variant
    logger.info(
        "assigned chat session %s of LLMClient %s to variant %s of experiment %s",
        prompt.pk,
        prompt.llmclient_id,  # type: ignore[attr-defined]
        variant,
        experiment.name,
    )
    return variant


__all__ = [
    "assign",
    "choose_variant",
    "has_started",
    "roll",
]
