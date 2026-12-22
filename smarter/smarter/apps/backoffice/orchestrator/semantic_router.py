"""
The ``semantic_router`` strategy's choice: the LLMClient whose example prompts mean most nearly what the objective does.

Each harness's ``config`` describes its route (:class:`~smarter.apps.backoffice.orchestrator.manifest.models.orchestrator.spec.SAMOrchestratorHarnessRoute`):
the ``utterances`` that it answers, the ``threshold`` that an objective's similarity to one of them must reach, and
whether it is the ``fallback`` for an objective that reaches no route's threshold. The ``router`` strategy asks an
LLM to choose; this one makes one embeddings call, which takes a fraction of the time and the tokens, and chooses the
same LLMClient for the same objective every time.

The embeddings come from the built-in OpenAI Provider, as the Orchestrator's owner may read it. The call is checked
against the budgets, journaled as the Orchestrator's, and charged, like any other LLM provider call. The entry has
each route's score, so that it can be shown later why an objective went where it did.
"""

from typing import Optional

from smarter.apps.backoffice.orchestrator.const import STEP_USER_AGENT
from smarter.apps.backoffice.orchestrator.exceptions import SmarterOrchestratorException
from smarter.apps.backoffice.orchestrator.manifest.models.orchestrator.spec import (
    SAMOrchestratorHarnessRoute,
    parse_routes,
)
from smarter.apps.backoffice.orchestrator.models import (
    OrchestrationRun,
    OrchestratorHarness,
)
from smarter.apps.backoffice.provider.const import (
    DEFAULT_EMBEDDING_MODEL,
    DEFAULT_EMBEDDING_PROVIDER,
)
from smarter.apps.backoffice.provider.services.semantic import (
    ProviderEmbedder,
    SemanticError,
    best_match,
    embed_exactly,
    reference_embeddings,
)
from smarter.apps.core.account.model_calls import (
    charge_model_call,
    journal_model_call,
    token_usage_document,
)
from smarter.apps.core.account.models import UserProfile
from smarter.apps.core.account.models.budget import charge_authorization
from smarter.apps.core.journal.enum import SmarterJournalThings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ORCHESTRATOR])

MAX_ROUTED_CHARACTERS = 8000
"""
The most characters of an objective that are compared with the routes.

An embedding model reads a limited number of tokens, and refuses a longer text. The LLMClient still gets the whole
objective.
"""


class SemanticRouterError(SmarterOrchestratorException):
    """An objective that could not be routed, which ends its run."""


def harness_routes(harnesses: list[OrchestratorHarness]) -> list[SAMOrchestratorHarnessRoute]:
    """
    Return each harness's route, from its ``config``.

    :param harnesses: The harnesses that may answer.
    :returns: Their routes, in the same order.
    :raises SemanticRouterError: If one's config is invalid, or the routes can't choose.
    """
    configs = [(harness.llmclient.name, harness.config) for harness in harnesses]
    try:
        return parse_routes(configs)
    except ValueError as e:
        raise SemanticRouterError(str(e)) from e


def score_routes(
    embedder: ProviderEmbedder, objective: str, routes: list[SAMOrchestratorHarnessRoute]
) -> list[Optional[float]]:
    """
    Return each route's score: the objective's similarity to the most similar of its utterances.

    :param embedder: Embeds the objective, and the utterances that aren't cached.
    :param objective: The run's objective.
    :param routes: The routes.
    :returns: Their scores, in the same order, None for one without utterances.
    :raises SemanticError: If the embeddings call failed.
    """
    model = DEFAULT_EMBEDDING_MODEL
    routed_text = objective[:MAX_ROUTED_CHARACTERS]
    [objective_vector] = embed_exactly(embedder.embed, model, [routed_text])
    scores: list[Optional[float]] = []
    for route in routes:
        if not route.utterances:
            scores.append(None)
            continue
        vectors = reference_embeddings(embedder.embed, embedder.locator, model, route.utterances)
        match = best_match(objective_vector, vectors, route.utterances)
        scores.append(match.score)
    return scores


def best_route(routes: list[SAMOrchestratorHarnessRoute], scores: list[Optional[float]]) -> Optional[int]:
    """
    Return the route that an objective takes.

    That is the one with the highest score of those that reach their own threshold, the first of equals, or else the
    fallback.

    :param routes: The routes.
    :param scores: Their scores, in the same order.
    :returns: The route's index, or None if no route reached its threshold and there is no fallback.
    """
    chosen: Optional[int] = None
    chosen_score = 0.0
    for index, route in enumerate(routes):
        score = scores[index]
        if score is None or score < route.threshold:
            continue
        if chosen is None or score > chosen_score:
            chosen = index
            chosen_score = score
    if chosen is not None:
        return chosen
    for index, route in enumerate(routes):
        if route.fallback:
            return index
    return None


def payers(run: OrchestrationRun) -> list[str]:
    """
    Return the record locators of those that a routing is charged to, besides its Provider.

    :param run: The run.
    :returns: The Orchestrator's, its owner's and the owner's account's.
    """
    owner: UserProfile = run.orchestrator.user_profile
    return [run.orchestrator.record_locator, owner.record_locator, owner.account.record_locator]


def record_routing(
    run: OrchestrationRun,
    embedder: ProviderEmbedder,
    harnesses: list[OrchestratorHarness],
    scores: list[Optional[float]],
    chosen: Optional[OrchestratorHarness],
) -> None:
    """
    Journal a routing, with each route's score, and charge its tokens.

    The entry names the run, which holds the objective, and not the objective itself.

    :param run: The run.
    :param embedder: The embedder that scored the routes, which counted the tokens.
    :param harnesses: The harnesses that could be chosen.
    :param scores: Their routes' scores, in the same order, or an empty list if the embeddings call failed.
    :param chosen: The harness that was chosen, or None.
    """
    orchestrator = run.orchestrator
    user_profile = run.started_by or orchestrator.user_profile
    request: SmarterDictType = {
        "orchestrator": orchestrator.record_locator,
        "run": run.pk,
        "strategy": orchestrator.strategy,
        "provider": embedder.provider_name,
        "model": DEFAULT_EMBEDDING_MODEL,
    }
    route_scores: SmarterDictType = {}
    for harness, score in zip(harnesses, scores):
        if score is not None:
            route_scores[harness.llmclient.name] = round(score, 4)
    response: SmarterDictType = {
        "chosen": chosen.llmclient.name if chosen is not None else None,
        "scores": route_scores,
        "usage": token_usage_document(embedder.prompt_tokens, 0, embedder.total_tokens),
    }
    journal_key = journal_model_call(
        sender=record_routing,
        thing=SmarterJournalThings.ORCHESTRATOR,
        resource_locator=orchestrator.record_locator,
        user_id=user_profile.user_id,  # type: ignore[attr-defined]
        request=request,
        response=response,
    )
    locators = [*payers(run), embedder.locator]
    charge_model_call(
        locators,
        embedder.prompt_tokens,
        0,
        embedder.total_tokens,
        provider=embedder.provider_name,
        model=DEFAULT_EMBEDDING_MODEL,
        journal_key=journal_key,
    )


def choose_harness(run: OrchestrationRun, harnesses: list[OrchestratorHarness]) -> OrchestratorHarness:
    """
    Choose the harness that answers a run's objective, by its meaning.

    :param run: The run.
    :param harnesses: The harnesses that may answer, in execution order.
    :returns: The chosen harness.
    :raises SemanticRouterError: If the routes are invalid, the objective can't be embedded, or no route matches it
        and there is no fallback.
    :raises SmarterBudgetExceededError: If a budget forbids the embeddings call.
    """
    routes = harness_routes(harnesses)
    owner_username = run.orchestrator.user_profile.user.username
    try:
        embedder = ProviderEmbedder.for_user(DEFAULT_EMBEDDING_PROVIDER, owner_username)
    except SemanticError as e:
        raise SemanticRouterError(f"The objective could not be routed. {e.message}") from e
    authorized = [*payers(run), embedder.locator]
    if run.started_by is not None:
        authorized.append(run.started_by.record_locator)
    charge_authorization(authorized, on_behalf_of=STEP_USER_AGENT)
    try:
        scores = score_routes(embedder, run.objective, routes)
    except SemanticError as e:
        if embedder.total_tokens:
            record_routing(run, embedder, harnesses, [], None)
        raise SemanticRouterError(f"The objective could not be routed. {e.message}") from e
    index = best_route(routes, scores)
    chosen = harnesses[index] if index is not None else None
    record_routing(run, embedder, harnesses, scores, chosen)
    known_scores = [score for score in scores if score is not None]
    highest = max(known_scores)
    if chosen is None:
        raise SemanticRouterError(
            f"No route matches the objective: the highest similarity is {highest:.2f}, and there is no fallback."
        )
    logger.info("run %s: routed to %s, highest similarity %.3f", run.pk, chosen.llmclient.name, highest)
    return chosen


__all__ = [
    "SemanticRouterError",
    "best_route",
    "choose_harness",
    "harness_routes",
    "record_routing",
    "score_routes",
]
