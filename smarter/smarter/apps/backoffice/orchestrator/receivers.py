"""
Django signal receivers of the orchestrator app.

They log the stages of a run, and the creation, update and deletion of Orchestrators. No receiver logs what a user or an
LLMClient wrote: a run's objective, plan, question, answer and result, and a step's error, stay out of the log.

When a run that a conversation started waits for an answer, or ends, its receiver also has the conversation's LLMClient
tell the user, with :func:`report`. The module connects the cache of the web console's Orchestrator list too, so that a
change to an Orchestrator or its harnesses clears the cached pages.

The signals are defined in :mod:`smarter.apps.backoffice.orchestrator.signals`.
"""

# pylint: disable=W0613,C0115

from django.db.models.signals import post_save, pre_delete
from django.dispatch import receiver

from smarter.lib import logging
from smarter.lib.django.listview_cache import connect_listview_cache
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .models import OrchestrationRun, OrchestrationStep, Orchestrator
from .models.orchestration_run import OrchestrationRunStatus
from .signals import (
    orchestration_plan_changed,
    orchestration_run_answered,
    orchestration_run_finished,
    orchestration_run_queued,
    orchestration_run_started,
    orchestration_run_waiting,
    orchestration_step_failed,
    orchestration_step_started,
    orchestration_step_succeeded,
    orchestrator_called,
)
from .tasks.queue import queue_report_orchestration_run

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ORCHESTRATOR])


def report(run: OrchestrationRun) -> None:
    """
    Queue a report of a run in the conversation that started it, if one did.

    :param run: The run. One that the api started has no conversation, and its caller reads its status.
    """
    if run.prompt_id is not None:  # type: ignore[attr-defined]
        queue_report_orchestration_run(run.pk, run.status)


@receiver(orchestrator_called, dispatch_uid="orchestrator_called")
def orchestrator_called_receiver(sender, orchestrator: Orchestrator, **kwargs):
    """
    Log a request to an Orchestrator's api, at DEBUG.

    The request's data is not logged: a run's objective is whatever the user wrote.

    :param sender: The class that sent the signal, the Orchestrator api view.
    :param orchestrator: The Orchestrator that was called.
    :param kwargs: Other signal arguments: ``request``, ``data``, ``args`` and ``kwargs`` (unused).
    """
    logger.debug("called %s (id %s)", orchestrator, orchestrator.pk)


@receiver(orchestration_run_queued, dispatch_uid="orchestration_run_queued")
def orchestration_run_queued_receiver(sender, run: OrchestrationRun, **kwargs):
    """
    Log that a run was queued.

    Its objective is not logged: it is whatever the user who started the run wrote.

    :param sender: The function that sent the signal, ``queue_execute_orchestration_run()``.
    :param run: The pending run.
    :param kwargs: Other signal arguments (unused).
    """
    logger.info("queued run %s of orchestrator %s", run.pk, run.orchestrator_id)  # type: ignore[attr-defined]


@receiver(orchestration_plan_changed, dispatch_uid="orchestration_plan_changed")
def orchestration_plan_changed_receiver(sender, run: OrchestrationRun, **kwargs):
    """
    Log, at DEBUG, that a run's plan changed, but not what it says.

    :param sender: The function that sent the signal, ``save_plan()``.
    :param run: The run.
    :param kwargs: Other signal arguments (unused).
    """
    logger.debug("the plan of run %s changed", run.pk)


@receiver(orchestration_run_waiting, dispatch_uid="orchestration_run_waiting")
def orchestration_run_waiting_receiver(sender, run: OrchestrationRun, **kwargs):
    """
    Log that a run asks the person who started it something, but not what, and have it asked in their conversation.

    :param sender: The function that sent the signal, ``ask_person()``.
    :param run: The waiting run.
    :param kwargs: Other signal arguments (unused).
    """
    logger.info("run %s waits for an answer", run.pk)
    report(run)


@receiver(orchestration_run_started, dispatch_uid="orchestration_run_started")
def orchestration_run_started_receiver(sender, run: OrchestrationRun, **kwargs):
    """
    Log that a worker started to execute a run, and its strategy.

    :param sender: The function that sent the signal, ``execute_run()``.
    :param run: The running run.
    :param kwargs: Other signal arguments (unused).
    """
    logger.info(
        "started run %s of orchestrator %s, strategy %s",
        run.pk,
        run.orchestrator_id,  # type: ignore[attr-defined]
        run.orchestrator.strategy,
    )


@receiver(orchestration_step_started, dispatch_uid="orchestration_step_started")
def orchestration_step_started_receiver(sender, run: OrchestrationRun, step: OrchestrationStep, **kwargs):
    """
    Log that a step's LLMClient is called.

    :param sender: The class that sent the signal, ``RunContext``.
    :param run: The run.
    :param step: The step.
    :param kwargs: Other signal arguments (unused).
    """
    logger.info("step %s of run %s started, llmclient %s", step.sequence, run.pk, step.harness.llmclient.name)


@receiver(orchestration_step_succeeded, dispatch_uid="orchestration_step_succeeded")
def orchestration_step_succeeded_receiver(sender, run: OrchestrationRun, step: OrchestrationStep, **kwargs):
    """
    Log that a step's LLMClient answered, but not what.

    :param sender: The class that sent the signal, ``RunContext``.
    :param run: The run.
    :param step: The step.
    :param kwargs: Other signal arguments (unused).
    """
    logger.info("step %s of run %s succeeded, llmclient %s", step.sequence, run.pk, step.harness.llmclient.name)


@receiver(orchestration_step_failed, dispatch_uid="orchestration_step_failed")
def orchestration_step_failed_receiver(sender, run: OrchestrationRun, step: OrchestrationStep, **kwargs):
    """
    Log that a step failed, but not its error message.

    The message may quote the LLM provider. It is kept in the step's row.

    :param sender: What sent the signal, ``RunContext`` or ``fail_lost_runs()``.
    :param run: The run.
    :param step: The step.
    :param kwargs: Other signal arguments (unused).
    """
    logger.warning("step %s of run %s failed, llmclient %s", step.sequence, run.pk, step.harness.llmclient.name)


@receiver(orchestration_run_answered, dispatch_uid="orchestration_run_answered")
def orchestration_run_answered_receiver(sender, run: OrchestrationRun, **kwargs):
    """
    Log that a waiting run got its answer, but not the answer itself.

    :param sender: The function that sent the signal, ``answer_run()``.
    :param run: The run.
    :param kwargs: Other signal arguments (unused).
    """
    logger.info("run %s got its answer", run.pk)


@receiver(orchestration_run_finished, dispatch_uid="orchestration_run_finished")
def orchestration_run_finished_receiver(sender, run: OrchestrationRun, **kwargs):
    """
    Log how a run ended, and have the conversation that started it tell its person, unless they cancelled it themselves.

    :param sender: The function that sent the signal, ``finish()``.
    :param run: The finished run.
    :param kwargs: Other signal arguments (unused).
    """
    logger.info("run %s %s after %s steps", run.pk, run.status, run.iteration_count)
    if run.status != OrchestrationRunStatus.CANCELLED:
        report(run)


@receiver(post_save, sender=Orchestrator)
def orchestrator_saved(sender, instance: Orchestrator, created: bool, **kwargs):
    """
    Log the creation or update of an Orchestrator, with its name and id.

    Its serialized fields are not logged: they include the owner's user profile, whose
    email address is personal data.

    :param sender: The model class.
    :param instance: The Orchestrator that was saved.
    :param created: True if the Orchestrator was created, False if it was updated.
    """
    if created:
        logger.info("created %s (id %s)", instance, instance.pk)
    else:
        logger.info("updated %s (id %s)", instance, instance.pk)


@receiver(pre_delete, sender=Orchestrator)
def orchestrator_deleted(sender, instance: Orchestrator, **kwargs):
    """
    Log that an Orchestrator is about to be deleted.

    :param sender: The model class.
    :param instance: The Orchestrator being deleted.
    """
    logger.info("%s", instance)


# the list view's cached pages are stale when the resources that it shows change. See smarter.apps.core.account.api.web.listview.
connect_listview_cache("Orchestrator", "orchestrator.Orchestrator", "orchestrator.OrchestratorHarness")
