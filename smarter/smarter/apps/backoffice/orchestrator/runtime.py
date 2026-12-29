"""
The orchestration runtime: check that an Orchestrator's run may start, then execute it, one step at a time (ADR-037).

:func:`smarter.apps.backoffice.orchestrator.tasks.queue.queue_execute_orchestration_run` starts a run.

A step is a prompt. It calls its harness LLMClient in-process, with
:func:`smarter.apps.frontoffice.llmclient.prompting.in_process.send_message`, through the same handler as the LLMClient
prompt api, as the LLMClient's owner, in a ``Prompt`` session of its own, so that tools, guardrails, the chat history,
charges and budgets apply to it exactly as to any other prompt. The user who started the run is each step's acting user,
whom MCP servers learn of.

.. code-block:: python

    run = queue_execute_orchestration_run(orchestrator, user_profile, "Prepare the board pack for Q4 2025.")
    # the Celery task execute_orchestration_run executes it, with execute_run(run.pk).
    run.refresh_from_db()
    run.status, run.result

It runs the ``sequential``, ``parallel``, ``supervisor``, ``router`` and ``semantic_router`` strategies, and a
``summarizer`` harness after any of them. ``voting`` and ``debate`` are refused, by name.

A run sends a signal of :mod:`smarter.apps.backoffice.orchestrator.signals` when it is queued, when it starts, after
each step, and when it finishes. Their receivers log the run.
"""

import datetime
from collections.abc import Callable
from dataclasses import dataclass
from http import HTTPStatus
from typing import Optional

from django.db import transaction
from django.utils import timezone

from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.core.account.models import User
from smarter.apps.core.account.models.budget import (
    SmarterBudgetExceededError,
    charge_authorization,
)
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.apps.frontoffice.llmclient.prompting import (
    SmarterLLMClientPromptError,
    assistant_text,
    extract_json_object,
    new_session,
    send_message,
)
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import required

from . import supervisor
from .const import LOST_RUN_MINUTES, STEP_USER_AGENT
from .exceptions import SmarterOrchestratorException
from .models import (
    OrchestrationRun,
    OrchestrationStep,
    Orchestrator,
    OrchestratorHarness,
)
from .models.orchestration_run import (
    OrchestrationRunStatus,
)
from .models.orchestrator import (
    OrchestrationStrategy,
)
from .plan import PlanProblemError, PlanStepStatus
from .semantic_router import (
    SemanticRouterError,
    choose_harness,
    harness_routes,
)
from .signals import (
    orchestration_run_finished,
    orchestration_run_started,
    orchestration_step_failed,
    orchestration_step_started,
    orchestration_step_succeeded,
)

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ORCHESTRATOR])

SUPPORTED_STRATEGIES = (
    OrchestrationStrategy.SEQUENTIAL,
    OrchestrationStrategy.PARALLEL,
    OrchestrationStrategy.SUPERVISOR,
    OrchestrationStrategy.ROUTER,
    OrchestrationStrategy.SEMANTIC_ROUTER,
)
"""The strategies that this version runs.

The others are refused, by name.
"""


class OrchestrationRefusedError(SmarterOrchestratorException):
    """A run that may not start, with the http status that says why."""

    def __init__(self, message: str, status: int = HTTPStatus.BAD_REQUEST):
        """
        Keep the HTTP status, with which the api answers.

        :param message: Why the run may not start.
        :param status: ``400``, or ``403`` if the user may not use every LLMClient of the Orchestrator.
        """
        super().__init__(message)
        self.status = status


class OrchestrationStepError(SmarterOrchestratorException):
    """A step that failed, which ends a sequential run."""


@dataclass
class StepOutput:
    """
    The outcome of one step.

    The next steps receive it: a step of a ``sequential`` run the outputs before it, and the summarizer all of them.
    """

    harness_name: str
    """The name of the harness's LLMClient."""

    text: str
    """What the LLMClient answered, or why it failed."""

    failed: bool
    """Whether the step failed."""


COORDINATOR_ROLES = {
    OrchestrationStrategy.SUPERVISOR: OrchestratorHarness.Role.PLANNER,
    OrchestrationStrategy.ROUTER: OrchestratorHarness.Role.ROUTER,
}
"""The role of the harness that coordinates a run of each strategy that has one: it decides who answers."""


@dataclass
class RunPlan:
    """
    The harnesses of a run: those that answer, in order, the one that coordinates them, if any, and the summarizer.

    In ``sequential`` and ``parallel``, every active harness but the summarizer answers, and in ``semantic_router``,
    one of them does. In ``supervisor``, the first active planner coordinates, and in ``router``, the first active
    router; neither answers the objective.
    """

    participants: list[OrchestratorHarness]
    """The harnesses that may answer, in execution order."""

    coordinator: Optional[OrchestratorHarness]
    """The planner or router, or None for a strategy without one."""

    summarizer: Optional[OrchestratorHarness]
    """The harness that writes the result from the answers of the others, or None."""

    def all(self) -> list[OrchestratorHarness]:
        """
        Return every harness of the plan.

        :returns: The participants, then the coordinator and the summarizer, if any.
        """
        retval = list(self.participants)
        if self.coordinator is not None:
            retval.append(self.coordinator)
        if self.summarizer is not None:
            retval.append(self.summarizer)
        return retval

    def participant_named(self, name: object) -> Optional[OrchestratorHarness]:
        """
        Return the participant whose LLMClient has the name, e.g. a planner's or a router's choice.

        :param name: The name, as a coordinator wrote it.
        :returns: The participant, or None.
        """
        if not isinstance(name, str):
            return None
        for harness in self.participants:
            if harness.llmclient.name == name.strip():
                return harness
        return None


def plan_run(orchestrator: Orchestrator) -> RunPlan:
    """
    Return the plan of a run of the Orchestrator: its active harnesses, by role and execution order.

    :param orchestrator: The Orchestrator.
    :returns: The plan.
    """
    harnesses = orchestrator.harnesses.filter(is_active=True).select_related("llmclient__user_profile__user")  # type: ignore[attr-defined]
    harnesses = harnesses.order_by("execution_order", "pk")
    coordinator_role = COORDINATOR_ROLES.get(orchestrator.strategy)  # type: ignore[call-overload]
    plan = RunPlan(participants=[], coordinator=None, summarizer=None)
    for harness in harnesses:
        if harness.role == OrchestratorHarness.Role.SUMMARIZER:
            if plan.summarizer is None:
                plan.summarizer = harness
        elif coordinator_role is not None and harness.role == coordinator_role:
            if plan.coordinator is None:
                plan.coordinator = harness
        else:
            plan.participants.append(harness)
    return plan


def check_may_run(orchestrator: Orchestrator, user: User) -> None:
    """
    Refuse a run that may not start.

    That is an inactive Orchestrator, a strategy that can't run yet, no harness to answer, no planner for a supervisor
    or router for a router, a semantic router whose routes can't choose, or a harness LLMClient that the user may not
    read. An Orchestrator must not become a way around an account's sharing, so the user who starts a run must be able
    to read every LLMClient that it calls (ADR-037).

    :param orchestrator: The Orchestrator.
    :param user: The user who starts the run.
    :raises OrchestrationRefusedError: If the run may not start.
    """
    if not orchestrator.is_active:
        raise OrchestrationRefusedError(f"The Orchestrator {orchestrator.name} is not active.")
    if orchestrator.strategy not in SUPPORTED_STRATEGIES:
        raise OrchestrationRefusedError(
            f"The strategy '{orchestrator.strategy}' can't run yet: only {', '.join(SUPPORTED_STRATEGIES)} can."
        )
    plan = plan_run(orchestrator)
    if not plan.participants:
        raise OrchestrationRefusedError(f"The Orchestrator {orchestrator.name} has no active harness to run.")
    coordinator_role = COORDINATOR_ROLES.get(orchestrator.strategy)  # type: ignore[call-overload]
    if coordinator_role is not None and plan.coordinator is None:
        raise OrchestrationRefusedError(
            f"The strategy '{orchestrator.strategy}' needs an active harness with the role {coordinator_role}."
        )
    if orchestrator.strategy == OrchestrationStrategy.SEMANTIC_ROUTER:
        try:
            harness_routes(plan.participants)
        except SemanticRouterError as e:
            raise OrchestrationRefusedError(e.message) from e
    llmclient_ids = {harness.llmclient.pk for harness in plan.all()}
    readable = LLMClient.objects.filter(pk__in=llmclient_ids).with_read_permission_for(user)  # type: ignore[attr-defined]
    if readable.count() != len(llmclient_ids):
        # which one is not said: an LLMClient that the user may not read is not disclosed.
        raise OrchestrationRefusedError(
            f"You may not use every LLMClient of the Orchestrator {orchestrator.name}.", status=HTTPStatus.FORBIDDEN
        )


def step_message(objective: str, earlier: list[StepOutput], instructions: Optional[str]) -> str:
    """
    Return the one user message that a step sends to its LLMClient.

    :param objective: The run's objective.
    :param earlier: The outputs of the steps that this one builds on, labeled by harness.
    :param instructions: The harness's own ``config.instructions``, if any.
    :returns: The message.
    """
    parts = [f"Objective: {objective}"]
    for output in earlier:
        if output.failed:
            parts.append(f"{output.harness_name} could not answer: {output.text}")
        else:
            parts.append(f"{output.harness_name} answered:\n{output.text}")
    if instructions:
        parts.append(instructions)
    return "\n\n".join(parts)


def harness_instructions(harness: OrchestratorHarness) -> Optional[str]:
    """
    Return a harness's ``config.instructions``, which end the message of its step.

    :param harness: The harness.
    :returns: The instructions, or None.
    """
    config = harness.config if isinstance(harness.config, dict) else {}
    instructions = config.get("instructions")
    if not isinstance(instructions, str) or not instructions.strip():
        return None
    return instructions.strip()


def new_step_prompt(run: OrchestrationRun, llmclient: LLMClient) -> Prompt:
    """
    Return a new Prompt session for a step, owned by its LLMClient's owner.

    :param run: The run.
    :param llmclient: The step's LLMClient.
    :returns: The session.
    """
    url = f"{smarter_settings.environment_url}/api/v1/orchestrators/{run.orchestrator.hashed_id}/runs/{run.pk}/"
    prompt = new_session(llmclient, url, STEP_USER_AGENT)
    return prompt


def call_llmclient(run: OrchestrationRun, prompt: Prompt, message: str) -> tuple[str, str]:
    """
    Send one message to a step's LLMClient, as its prompt api does, as its owner, with the run's starter acting.

    :param run: The run.
    :param prompt: The step's session, whose LLMClient answers.
    :param message: The message.
    :returns: The text it answered, and an error, or an empty string if it succeeded.
    """
    starter = None
    if run.started_by is not None:
        starter = run.started_by.user
    # the signed-in person pays for the run that their conversation started, as they do for its prompts.
    payer = run.started_by if run.prompt_id is not None else None  # type: ignore[attr-defined]
    try:
        result = send_message(prompt, message, acting=starter, prompting_user_profile=payer)
    except SmarterLLMClientPromptError as e:
        return "", str(e)
    text = assistant_text(result)
    if not text:
        return "", "The LLMClient gave no answer."
    return text, ""


class IterationsExhaustedError(SmarterOrchestratorException):
    """A run that has taken ``maxIterations`` steps, and may take no more."""


class RunStoppedError(SmarterOrchestratorException):
    """A run that ended while a worker carried it out, e.g. because the person cancelled it."""


@dataclass
class RunContext:
    """
    A run while it executes, and its plan of harnesses.

    A harness that answers twice, e.g. a planner, keeps its conversation, unless it is asked two things at once.
    """

    run: OrchestrationRun
    """The run."""

    plan: RunPlan
    """Its harnesses."""

    def session(self, harness: OrchestratorHarness) -> Prompt:
        """
        Return the harness's session in this run, or a new one the first time, and while a step uses it.

        :param harness: The harness.
        :returns: The session.
        """
        steps = OrchestrationStep.objects.filter(run=self.run, harness=harness)
        busy = steps.filter(status=OrchestrationStep.StepStatus.RUNNING).values_list("prompt_id", flat=True)
        last = steps.exclude(prompt_id__in=list(busy)).select_related("prompt__llmclient").order_by("-sequence").first()
        if last is not None:
            return last.prompt
        return new_step_prompt(self.run, harness.llmclient)

    def start_step(self, harness: OrchestratorHarness) -> OrchestrationStep:
        """
        Record that a step starts, with its place in the run and its session.

        The run's row is locked meanwhile, because another worker may start a step of the same run.

        :param harness: The step's harness.
        :returns: The step, ``running``.
        :raises RunStoppedError: If the run has ended.
        :raises IterationsExhaustedError: If the run has taken ``maxIterations`` steps.
        """
        with transaction.atomic():
            run = OrchestrationRun.objects.select_for_update().get(pk=self.run.pk)
            if run.status != OrchestrationRunStatus.RUNNING:
                raise RunStoppedError(f"The run is {run.status}.")
            limit = self.run.orchestrator.max_iterations
            if run.iteration_count >= limit:
                raise IterationsExhaustedError(f"The run reached its maxIterations, {limit}.")
            run.iteration_count += 1
            run.save(update_fields=["iteration_count", "updated_at"])
            self.run.iteration_count = run.iteration_count
            return OrchestrationStep.objects.create(
                run=self.run,
                harness=harness,
                prompt=self.session(harness),
                sequence=run.iteration_count,
                status=OrchestrationStep.StepStatus.RUNNING,
            )

    def step(self, harness: OrchestratorHarness, message: str) -> StepOutput:
        """
        Execute one step: check the iterations left and the budgets, call the harness's LLMClient, and record it.

        :param harness: The step's harness.
        :param message: The message to send.
        :returns: What the step produced.
        :raises RunStoppedError: If the run has ended.
        :raises IterationsExhaustedError: If the run has taken ``maxIterations`` steps.
        """
        run = self.run
        llmclient = harness.llmclient
        locators = [run.orchestrator.record_locator, llmclient.record_locator]
        if run.started_by is not None:
            locators.append(run.started_by.record_locator)
        step = self.start_step(harness)
        orchestration_step_started.send(sender=self.__class__, run=run, step=step)
        try:
            charge_authorization(locators, on_behalf_of=STEP_USER_AGENT)
            text, error = call_llmclient(run, step.prompt, message)
        except SmarterBudgetExceededError as e:
            text, error = "", str(e.message)
        # a step's failure is recorded, and its message kept from the log: it may quote the LLM provider.
        except Exception as e:  # pylint: disable=broad-except
            logger.error(
                "step %s of run %s failed: %s",
                step.sequence,
                run.pk,
                type(e).__name__,
            )
            text, error = "", "The step failed."
        step.status = OrchestrationStep.StepStatus.SUCCEEDED
        if error:
            step.status = OrchestrationStep.StepStatus.FAILED
        step.error_message = error or None
        step.save(update_fields=["status", "error_message", "updated_at"])
        if error:
            orchestration_step_failed.send(sender=self.__class__, run=run, step=step)
            return StepOutput(harness_name=llmclient.name, text=error, failed=True)
        orchestration_step_succeeded.send(sender=self.__class__, run=run, step=step)
        return StepOutput(harness_name=llmclient.name, text=text, failed=False)

    def required_step(self, harness: OrchestratorHarness, message: str) -> StepOutput:
        """
        Execute one step whose failure ends the run, e.g. a coordinator's or the summarizer's.

        :param harness: The step's harness.
        :param message: The message to send.
        :returns: What the step produced.
        :raises OrchestrationStepError: If it failed.
        """
        output = self.step(harness, message)
        if output.failed:
            raise OrchestrationStepError(f"{output.harness_name} failed: {output.text}")
        return output


def roster(plan: RunPlan) -> str:
    """
    Return the list of the harnesses that a coordinator may choose from: each LLMClient's name and description.

    :param plan: The run's plan.
    :returns: One line per participant.
    """
    lines = []
    for harness in plan.participants:
        description = harness.llmclient.description or "no description"
        lines.append(f"- {harness.llmclient.name}: {description}")
    return "\n".join(lines)


def coordinator_message(lines: list[str], instructions: Optional[str]) -> str:
    """
    Return a message to a coordinator: its lines, then its harness's instructions.

    :param lines: The message's paragraphs.
    :param instructions: The coordinator's ``config.instructions``, if any.
    :returns: The message.
    """
    parts = list(lines)
    if instructions:
        parts.append(instructions)
    return "\n\n".join(parts)


def run_fixed(context: RunContext) -> list[StepOutput]:
    """
    Run ``sequential`` or ``parallel``: every participant, in order.

    In ``sequential``, each receives the outputs before it, and a failed step ends the run. In ``parallel``, each
    receives only the objective, and a failed step is passed on to the summarizer.

    :param context: The run.
    :returns: The participants' outputs.
    :raises OrchestrationStepError: If a step of a sequential run failed.
    """
    run = context.run
    sequential = run.orchestrator.strategy == OrchestrationStrategy.SEQUENTIAL
    outputs: list[StepOutput] = []
    for harness in context.plan.participants:
        earlier: list[StepOutput] = []
        if sequential:
            earlier = outputs
        message = step_message(run.objective, earlier, harness_instructions(harness))
        output = context.step(harness, message)
        outputs.append(output)
        if output.failed and sequential:
            raise OrchestrationStepError(f"{output.harness_name} failed: {output.text}")
    return outputs


def run_router(context: RunContext) -> list[StepOutput]:
    """
    Run ``router``: the router chooses one participant, which answers the objective.

    :param context: The run.
    :returns: The chosen participant's output.
    :raises OrchestrationStepError: If the router failed, chose no participant, or the chosen one failed.
    """
    run = context.run
    router = required(context.plan.coordinator, "router")
    message = coordinator_message(
        [
            f"Objective: {run.objective}",
            f"Choose the one assistant best suited to the objective:\n{roster(context.plan)}",
            'Answer with only JSON: {"harness": "<the assistant\'s name>"}',
        ],
        harness_instructions(router),
    )
    choice = context.required_step(router, message)
    decision = extract_json_object(choice.text) or {}
    chosen = context.plan.participant_named(decision.get("harness"))
    if chosen is None:
        raise OrchestrationStepError(f"{choice.harness_name} chose no assistant of this Orchestrator.")
    answer = context.required_step(chosen, step_message(run.objective, [], harness_instructions(chosen)))
    return [answer]


def run_semantic_router(context: RunContext) -> list[StepOutput]:
    """
    Run ``semantic_router``: the participant whose example prompts mean most nearly what the objective does answers it.

    :param context: The run.
    :returns: The chosen participant's output.
    :raises OrchestrationStepError: If a budget forbids the choice, no participant matches, or the chosen one failed.
    """
    run = context.run
    try:
        chosen = choose_harness(run, context.plan.participants)
    except (SemanticRouterError, SmarterBudgetExceededError) as e:
        raise OrchestrationStepError(str(e.message)) from e
    answer = context.required_step(chosen, step_message(run.objective, [], harness_instructions(chosen)))
    return [answer]


class RunContinuesLater(Exception):
    """A supervisor's run that other tasks go on with, or that waits for a person, so this task ends."""


def take_turn(context: RunContext, lines: list[str]) -> list[StepOutput]:
    """
    Ask a supervisor's planner what to do next, until its answer can be carried out.

    :param context: The run.
    :param lines: What the planner is told.
    :returns: The assistants' outputs, then the planner's result, once the objective is achieved.
    :raises RunContinuesLater: If the planner wrote a plan, whose steps are now queued, or asked the person something.
    :raises OrchestrationStepError: If the planner failed.
    :raises IterationsExhaustedError: If the planner didn't finish within ``maxIterations`` steps.
    """
    run = context.run
    planner = required(context.plan.coordinator, "planner")
    instructions = harness_instructions(planner)
    while True:
        answer = context.required_step(planner, coordinator_message(lines, instructions))
        decision = extract_json_object(answer.text) or {}
        if decision.get("done") is True:
            result = decision.get("result")
            text = str(result) if result else answer.text
            outputs = supervisor_outputs(run)
            outputs.append(StepOutput(harness_name=answer.harness_name, text=text, failed=False))
            return outputs
        question = decision.get("question")
        if question and run.prompt_id is not None:  # type: ignore[attr-defined]
            supervisor.ask_person(run.pk, str(question))
            raise RunContinuesLater()
        try:
            names = [harness.llmclient.name for harness in context.plan.participants]
            supervisor.adopt_plan(run.pk, decision, names)
        except PlanProblemError as e:
            lines = [str(e), supervisor.protocol(run)]
            continue
        supervisor.start_steps(run.pk)
        raise RunContinuesLater()


def supervisor_outputs(run: OrchestrationRun) -> list[StepOutput]:
    """
    Return what the assistants of a supervisor's run produced, for its summarizer.

    :param run: The run.
    :returns: The outputs, in the plan's order.
    """
    run.refresh_from_db(fields=["plan"])
    outputs = []
    for step in supervisor.plan_of(run).steps:
        if step.is_finished:
            failed = step.status == PlanStepStatus.FAILED
            outputs.append(StepOutput(harness_name=step.llmclient, text=step.answer, failed=failed))
    return outputs


def run_supervisor(context: RunContext) -> list[StepOutput]:
    """
    Begin a ``supervisor`` run: tell the planner the objective, and who can work on it.

    See :mod:`smarter.apps.backoffice.orchestrator.supervisor` for how the run goes on.

    :param context: The run.
    :returns: The planner's result, if it needs nobody.
    :raises RunContinuesLater: If the run goes on in other tasks.
    """
    run = context.run
    lines = [
        f"Objective: {run.objective}",
        f"You may ask these assistants:\n{roster(context.plan)}",
        supervisor.protocol(run),
    ]
    return take_turn(context, lines)


STRATEGY_RUNNERS = {
    OrchestrationStrategy.SEQUENTIAL: run_fixed,
    OrchestrationStrategy.PARALLEL: run_fixed,
    OrchestrationStrategy.ROUTER: run_router,
    OrchestrationStrategy.SEMANTIC_ROUTER: run_semantic_router,
    OrchestrationStrategy.SUPERVISOR: run_supervisor,
}
"""The function that runs each strategy that this version runs."""


def result_of(context: RunContext, outputs: list[StepOutput]) -> str:
    """
    Return a run's result: the last output's text, or the summarizer's, which answers last, from every output.

    :param context: The run.
    :param outputs: What its steps produced.
    :returns: The result.
    :raises OrchestrationStepError: If the summarizer failed.
    :raises IterationsExhaustedError: If ``maxIterations`` stopped the run.
    """
    summarizer = context.plan.summarizer
    if summarizer is not None:
        message = step_message(context.run.objective, outputs, harness_instructions(summarizer))
        outputs.append(context.required_step(summarizer, message))
    last = outputs[-1]
    return last.text


def finish(run: OrchestrationRun, status: str, result: Optional[str] = None, error: Optional[str] = None) -> None:
    """
    Record how a run ended, unless it ended already, e.g. because the person cancelled it.

    :param run: The run.
    :param status: Its final status.
    :param result: Its result's text, if any.
    :param error: Why it failed, if it did.
    """
    with transaction.atomic():
        ending = supervisor.locked_run(run.pk)
        if ending is None:
            return
        if ending.plan is not None:
            plan = supervisor.plan_of(ending)
            plan.cancel()
            ending.plan = plan.model_dump(mode="json")
        ending.status = status
        ending.completed_at = timezone.now()
        ending.error_message = error
        if result is not None:
            ending.result = {"text": result}
        ending.save()
    orchestration_run_finished.send(sender=finish, run=ending)


def carry_out(run: OrchestrationRun, work: Callable[[RunContext], list[StepOutput]]) -> None:
    """
    Do one task's part of a run, and record how the run ended, if it did.

    :param run: The run.
    :param work: The part, which returns the run's outputs once it is done.
    """
    context = RunContext(run=run, plan=plan_run(run.orchestrator))
    try:
        result = result_of(context, work(context))
    except (RunContinuesLater, RunStoppedError):
        return
    except OrchestrationStepError as e:
        finish(run, OrchestrationRunStatus.FAILED, error=str(e))
        return
    except IterationsExhaustedError as e:
        finish(run, OrchestrationRunStatus.MAX_ITERATIONS_EXCEEDED, error=str(e))
        return
    except Exception as e:  # pylint: disable=broad-except
        logger.error("run %s failed: %s", run.pk, type(e).__name__)
        finish(run, OrchestrationRunStatus.FAILED, error="The run failed.")
        return
    finish(run, OrchestrationRunStatus.SUCCEEDED, result=result)


def run_of(run_id: int, status: str) -> Optional[OrchestrationRun]:
    """
    Return a run, if it has the status that a task expects.

    :param run_id: The run's id.
    :param status: The status.
    :returns: The run, with what its steps need, or None.
    """
    runs = OrchestrationRun.objects.select_related("orchestrator", "started_by__user")
    run = runs.filter(pk=run_id, status=status).first()
    if run is None:
        logger.warning("run %s is not %s", run_id, status)
    return run


def execute_run(run_id: int) -> None:
    """
    Execute a pending run, and record its result, or why it failed.

    A run that isn't pending is left as it is. A ``supervisor`` run goes on in tasks of its own.

    :param run_id: The run's id.
    """
    run = run_of(run_id, OrchestrationRunStatus.PENDING)
    if run is None:
        return
    # the update finds the row only if nothing else, e.g. a second delivery or a cancel, was first.
    claimed = OrchestrationRun.objects.filter(pk=run_id, status=OrchestrationRunStatus.PENDING).update(
        status=OrchestrationRunStatus.RUNNING, started_at=timezone.now(), updated_at=timezone.now()
    )
    if not claimed:
        return
    run.refresh_from_db(fields=["status", "started_at"])
    orchestration_run_started.send(sender=execute_run, run=run)
    runner = STRATEGY_RUNNERS[run.orchestrator.strategy]  # type: ignore[index]
    carry_out(run, runner)


def continue_run(run_id: int, answer: str = "") -> None:
    """
    Take a supervisor's planner's next turn: tell it what became of its plan's steps, or what the person answered.

    :param run_id: The run's id.
    :param answer: The person's answer to the planner's question, or empty.
    """
    run = run_of(run_id, OrchestrationRunStatus.RUNNING)
    if run is None:
        return
    with transaction.atomic():
        locked = supervisor.locked_run(run_id)
        if locked is None:
            return
        plan = supervisor.plan_of(locked)
        lines = supervisor.news_lines(locked, plan, answer)
        supervisor.save_plan(locked, plan)
    carry_out(run, lambda context: take_turn(context, lines))


def carry_out_plan_step(run_id: int, key: str) -> None:
    """
    Carry out one step of a supervisor's plan, then start those that waited for it.

    :param run_id: The run's id.
    :param key: The step's key.
    """
    run = run_of(run_id, OrchestrationRunStatus.RUNNING)
    if run is None:
        return
    plan = supervisor.plan_of(run)
    step = plan.step(key)
    if step is None or step.status != PlanStepStatus.RUNNING:
        logger.warning("run %s: the step %s is not running", run_id, key)
        return

    def ask(context: RunContext) -> list[StepOutput]:
        """
        Ask the step's LLMClient its question, record the answer, and start the steps that waited for it.

        :param context: The run's context.
        :raises RunContinuesLater: Always, because the run continues in other tasks.
        """
        harness = context.plan.participant_named(step.llmclient)
        if harness is None:
            supervisor.finish_step(run_id, key, "It isn't a part of this Orchestrator any more.", failed=True)
        else:
            message = supervisor.step_question(run, plan, step, harness_instructions(harness))
            output = context.step(harness, message)
            supervisor.finish_step(run_id, key, output.text, failed=output.failed)
        supervisor.start_steps(run_id)
        raise RunContinuesLater()

    carry_out(run, ask)


def fail_lost_runs() -> list[int]:
    """
    Give up the runs whose worker is gone, e.g. because its pod was replaced.

    :returns: Their ids.
    """
    oldest = timezone.now() - datetime.timedelta(minutes=LOST_RUN_MINUTES)
    lost = OrchestrationRun.objects.filter(status=OrchestrationRunStatus.RUNNING, updated_at__lt=oldest)
    failed = []
    for run in lost:
        steps = OrchestrationStep.objects.filter(run=run, status=OrchestrationStep.StepStatus.RUNNING)
        for step in steps.select_related("harness__llmclient"):
            step.status = OrchestrationStep.StepStatus.FAILED
            step.error_message = "The step stopped unexpectedly."
            step.save(update_fields=["status", "error_message", "updated_at"])
            orchestration_step_failed.send(sender=fail_lost_runs, run=run, step=step)
        finish(run, OrchestrationRunStatus.FAILED, error="The run stopped unexpectedly.")
        failed.append(run.pk)
    return failed


__all__ = [
    "IterationsExhaustedError",
    "OrchestrationRefusedError",
    "OrchestrationStepError",
    "RunContext",
    "RunPlan",
    "RunStoppedError",
    "StepOutput",
    "SUPPORTED_STRATEGIES",
    "carry_out_plan_step",
    "check_may_run",
    "continue_run",
    "execute_run",
    "fail_lost_runs",
    "plan_run",
    "step_message",
]
