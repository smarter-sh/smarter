"""
What happens to a prompt: the guardrails that it passes on its way to the model, and the reply on its way back.

:func:`prompt_path` describes it for an LLMClient, and for a Proxy. It asks the
:class:`~smarter.apps.backoffice.guardrail.services.pipeline.GuardrailPipeline` that screens their prompts which
guardrails run, and in which order.

:func:`try_text` runs those guardrails on a text of the user's, as a dry run: nothing is recorded for review, and the
text goes nowhere but to the models of the guardrails that use one, whose calls are charged as ever.
"""

from typing import Literal, Optional, Union

from django.http import HttpRequest

from smarter.apps.backoffice.api.v1.cli.brokers import Brokers
from smarter.apps.backoffice.console.console_pages import console_url
from smarter.apps.backoffice.console.dependency_tree import (
    DependencyTree,
    SAMDependencyTreeNode,
)
from smarter.apps.backoffice.console.resource_detail import nodes_of_rows
from smarter.apps.backoffice.guardrail.manifest.enum import SAMGuardrailStrategy
from smarter.apps.backoffice.guardrail.models import (
    Guardrail,
    GuardrailAction,
    GuardrailMode,
)
from smarter.apps.backoffice.guardrail.models import GuardrailStage as StoredStage
from smarter.apps.backoffice.guardrail.services import GuardrailPipeline, GuardrailStage
from smarter.apps.backoffice.guardrail.services.charges import charge_guardrail_usage
from smarter.apps.backoffice.guardrail.services.strategies.clients import metered_usage
from smarter.apps.backoffice.provider.models import Provider
from smarter.apps.backoffice.provider.services.text_completion.contracts import (
    PipelineResult,
)
from smarter.apps.backoffice.proxy.models import Proxy, ProxyGuardrails
from smarter.apps.core.account.models import UserProfile, charge_authorization
from smarter.apps.core.manifest.broker import SAMDependents
from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.apps.frontoffice.llmclient.models import LLMClient, LLMClientGuardrails
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.openai.messages import content_text, reply, reply_texts, user_message

from .contract import (
    PromptCheck,
    PromptModel,
    PromptPath,
    TriedCheck,
    TriedText,
    TryResult,
)

PromptTarget = Union[LLMClient, Proxy]
"""What a prompt is sent to."""

NOT_TOOLS = frozenset(
    {
        SAMKinds.PROVIDER.value,
        SAMKinds.GUARDRAIL.value,
        SAMKinds.CUSTOM_DOMAIN.value,
        SAMKinds.AUTH_TOKEN_V2.value,
        SAMKinds.SECRET.value,
    }
)
"""The kinds that an LLMClient refers to, but that its model can't use to answer."""


def target_kind(target: PromptTarget) -> Literal["LLMClient", "Proxy"]:
    """
    Return the SAM kind of what a prompt is sent to.

    :param target: The LLMClient or Proxy.
    :returns: Its kind.
    """
    if isinstance(target, Proxy):
        return "Proxy"
    return "LLMClient"


def references_of(target: PromptTarget) -> SAMDependents:
    """
    Return the kinds and rows of everything that an LLMClient or a Proxy refers to.

    :param target: The LLMClient or Proxy.
    :returns: The kinds and rows, as its broker lists them.
    """
    broker_class = Brokers.get_broker(target_kind(target))
    if broker_class is None:
        return []
    return broker_class.references(target)


def reference_nodes(request: HttpRequest, target: PromptTarget, groups: SAMDependents) -> list[SAMDependencyTreeNode]:
    """
    Return a node for each resource that an LLMClient or a Proxy refers to, as the request's user may see it.

    :param request: The request.
    :param target: The LLMClient or Proxy.
    :param groups: The kinds and rows.
    :returns: The nodes. One that the user may not read isn't named.
    """
    tree = DependencyTree(request.user)
    nodes = nodes_of_rows(tree, groups)
    return nodes


def pipeline_of(target: PromptTarget) -> GuardrailPipeline:
    """
    Return the pipeline that screens the prompts of an LLMClient or a Proxy.

    :param target: The LLMClient or Proxy.
    :returns: The pipeline, with its active guardrails in the order in which they run.
    """
    if isinstance(target, Proxy):
        return GuardrailPipeline.for_proxy(target)
    return GuardrailPipeline.for_llmclient(target)


def readable_guardrail_ids(guardrails: list[Guardrail], user) -> set[int]:
    """
    Return the ids of the guardrails that a user may read.

    :param guardrails: The guardrails.
    :param user: The user.
    :returns: The ids of those that they may read.
    """
    pks = [guardrail.pk for guardrail in guardrails]
    readable = Guardrail.objects.filter(pk__in=pks).with_read_permission_for(user)  # type: ignore[attr-defined]
    return set(readable.values_list("pk", flat=True))


def prompt_check(guardrail: Guardrail) -> PromptCheck:
    """
    Describe what a guardrail does to a prompt.

    :param guardrail: The guardrail, which the user may read.
    :returns: Its description.
    """
    is_monitor = guardrail.mode == GuardrailMode.MONITOR
    # the pipeline blocks for a failed check only if it enforces the guardrail.
    blocks_on_failure = guardrail.fail_closed and not is_monitor
    can_block = blocks_on_failure or (guardrail.action == GuardrailAction.BLOCK and not is_monitor)
    return PromptCheck(
        name=guardrail.name,
        description=guardrail.description or "",
        url=console_url(guardrail.record_locator),
        priority=guardrail.priority,
        action=guardrail.action,  # type: ignore[arg-type]
        is_monitor=is_monitor,
        blocks_on_failure=blocks_on_failure,
        calls_model=guardrail.strategy not in SAMGuardrailStrategy.locating(),
        is_both=guardrail.stage == StoredStage.BOTH,
        message=guardrail.effective_message if can_block else None,
    )


def guardrails_that_are_off(target: PromptTarget, user) -> list[str]:
    """
    Return the names of the guardrails that an LLMClient or a Proxy lists, but that are turned off.

    :param target: The LLMClient or Proxy.
    :param user: The user.
    :returns: The names of those that the user may read, in order.
    """
    if isinstance(target, Proxy):
        pks = list(ProxyGuardrails.objects.filter(proxy=target).values_list("guardrail_id", flat=True))
    else:
        pks = list(LLMClientGuardrails.objects.filter(llmclient=target).values_list("guardrail_id", flat=True))
    guardrails = Guardrail.objects.filter(pk__in=pks, is_active=False)
    readable = guardrails.with_read_permission_for(user)  # type: ignore[attr-defined]
    return list(readable.order_by("name").values_list("name", flat=True))


def prompt_model(request: HttpRequest, target: PromptTarget) -> PromptModel:
    """
    Describe the model that answers the prompts of an LLMClient or a Proxy.

    :param request: The request, whose user learns only the names of what they may read.
    :param target: The LLMClient or Proxy.
    :returns: The model, its Provider and its tools.
    """
    groups = references_of(target)
    tools: list[str] = []
    hidden_tools = 0
    provider_name: Optional[str] = None
    provider_model: Optional[str] = None
    for node in reference_nodes(request, target, groups):
        if node.kind == SAMKinds.PROVIDER.value:
            provider_name = node.name
            if node.readable and node.recordLocator:
                provider = Provider.get_object_by_locator(node.recordLocator)
                provider_model = getattr(provider, "default_model", None)
        elif node.kind in NOT_TOOLS:
            continue
        elif node.name:
            tools.append(node.name)
        else:
            hidden_tools += 1
    if isinstance(target, Proxy):
        # the caller's request names the model, and has its own tools.
        return PromptModel(provider=provider_name)
    model = target.default_model or provider_model
    return PromptModel(provider=provider_name, model=model, tools=tools, hidden_tools=hidden_tools)


def prompt_path(request: HttpRequest, target: PromptTarget) -> PromptPath:
    """
    Describe what happens to a prompt that is sent to an LLMClient, or through a Proxy.

    :param request: The request, whose user may read the LLMClient or Proxy.
    :param target: The LLMClient or Proxy.
    :returns: The guardrails before and after the model, in the order in which they run, and the model.
    """
    pipeline = pipeline_of(target)
    readable = readable_guardrail_ids(pipeline.guardrails, request.user)

    def checks(stage: GuardrailStage) -> list[PromptCheck]:
        """
        Describe the Guardrails of one stage, in the order in which they run.

        :param stage: Before or after the model.
        :returns: One check per Guardrail. The check of a Guardrail that the user may not read is empty.
        """
        retval = []
        for guardrail in pipeline.guardrails_for(stage):
            check = prompt_check(guardrail) if guardrail.pk in readable else PromptCheck()
            retval.append(check)
        return retval

    return PromptPath(
        kind=target_kind(target),
        name=target.name,
        is_on=target.is_active if isinstance(target, Proxy) else True,
        input=checks(GuardrailStage.PRE),
        model=prompt_model(request, target),
        output=checks(GuardrailStage.POST),
        off=guardrails_that_are_off(target, request.user),
    )


###############################################################################
# Trying a text
###############################################################################
def screen_text(pipeline: GuardrailPipeline, text: str, stage: GuardrailStage) -> tuple[PipelineResult, str]:
    """
    Run a pipeline on a text, as the user's message or as the LLM's reply.

    :param pipeline: The pipeline.
    :param text: The text.
    :param stage: Whether it is a message (pre), or a reply (post).
    :returns: The pipeline's result, and the text as the pipeline left it.
    """
    if stage == GuardrailStage.PRE:
        result = pipeline.run_pre([user_message(text)])
        screened_message = result.messages()[0]
        screened = content_text(screened_message.get(OpenAIMessageKeys.MESSAGE_CONTENT_KEY))
        return result, screened
    result = pipeline.run_post(reply([text]))
    screened = reply_texts(result.completion())[0]
    return result, screened


def tried_check(guardrail: Guardrail, result: PipelineResult) -> TriedCheck:
    """
    Say what a guardrail did to a text.

    :param guardrail: The guardrail.
    :param result: The result of a pipeline of that guardrail alone.
    :returns: What it did, without its name.
    """
    outcome = result.outcomes[0]
    if outcome.error:
        return TriedCheck(outcome="failed_blocked" if result.blocked else "failed")
    if not outcome.findings:
        return TriedCheck(outcome="passed")
    reason = outcome.findings[0].rationale
    if guardrail.mode == GuardrailMode.MONITOR:
        return TriedCheck(outcome="monitored", reason=reason)
    if guardrail.action == GuardrailAction.LOG:
        return TriedCheck(outcome="logged", reason=reason)
    return TriedCheck(outcome=result.disposition.value, reason=reason)  # type: ignore[arg-type]


def run_checks(guardrails: list[Guardrail], tried: TriedText, readable: set[int]) -> TryResult:
    """
    Run the guardrails of a stage on a text, one at a time, to see what each does.

    Each is run by a pipeline of its own, on the text as the ones before it left it, as one pipeline of them all does.

    :param guardrails: The guardrails of the stage, in the order in which they run.
    :param tried: The text.
    :param readable: The ids of the guardrails that the user may read.
    :returns: What they did.
    """
    is_input = tried.stage == "input"
    stage = GuardrailStage.PRE if is_input else GuardrailStage.POST
    text = tried.text
    checks: list[TriedCheck] = []
    for guardrail in guardrails:
        pipeline = GuardrailPipeline([guardrail], record_events=False)
        result, text_after = screen_text(pipeline, text, stage)
        check = tried_check(guardrail, result)
        if guardrail.pk in readable:
            check.name = guardrail.name
        else:
            check.reason = None
        checks.append(check)
        if result.blocked:
            return TryResult(stage=tried.stage, checks=checks, is_blocked=True, text=result.fallback_message or "")
        if text_after != text:
            check.text = text_after
            text = text_after
    return TryResult(stage=tried.stage, checks=checks, is_blocked=False, text=text)


def try_text(target: PromptTarget, tried: TriedText, user_profile: UserProfile) -> TryResult:
    """
    Run the guardrails of an LLMClient or a Proxy on a text, without sending it to the model.

    It is a dry run: no event is recorded, and nothing awaits review. A guardrail that uses a model of its own still
    calls it, and the call is charged to the user who tries the text, as a prompt in the workbench is.

    :param target: The LLMClient or Proxy, which the user may read.
    :param tried: The text.
    :param user_profile: The user, who pays.
    :returns: What each guardrail did, and what is left of the text.
    :raises SmarterBudgetExceededError: If a guardrail uses a model, and a budget forbids charges to the user, their
        account, or the LLMClient or Proxy.
    """
    stage = GuardrailStage.PRE if tried.stage == "input" else GuardrailStage.POST
    guardrails = pipeline_of(target).guardrails_for(stage)
    readable = readable_guardrail_ids(guardrails, user_profile.user)
    calls_model = any(guardrail.strategy not in SAMGuardrailStrategy.locating() for guardrail in guardrails)
    if calls_model:
        locators = [target.record_locator, user_profile.record_locator, user_profile.account.record_locator]
        charge_authorization(locators, try_text.__name__)
    with metered_usage() as meter:
        try:
            result = run_checks(guardrails, tried, readable)
        finally:
            charge_guardrail_usage(meter, user_profile, target.record_locator)
    return result


__all__ = ["PromptTarget", "prompt_path", "reference_nodes", "references_of", "target_kind", "try_text"]
