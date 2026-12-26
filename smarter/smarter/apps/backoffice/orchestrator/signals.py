"""
Signals of the orchestrator app.

They announce the Orchestrator's api calls and each step of a run's lifecycle: a run is queued
by :func:`smarter.apps.backoffice.orchestrator.tasks.queue.queue_execute_orchestration_run`, then started, stepped and finished by
:func:`smarter.apps.backoffice.orchestrator.runtime.execute_run`, in a Celery worker. A run's signals let the
platform observe it, e.g. to notify the user who started it, or to meter its steps, without
polling its status.

Example::

    from django.dispatch import receiver
    from smarter.apps.backoffice.orchestrator.signals import orchestration_run_finished

    @receiver(orchestration_run_finished)
    def notify(sender, run, **kwargs):
        ...
"""

from django.dispatch import Signal

orchestrator_called = Signal()
"""
Signal triggered when a orchestrator is called.

Arguments:
    orchestrator (Orchestrator): The orchestrator instance.
    request (HttpRequest): The HTTP request object.
    args: Positional arguments.
    kwargs: Keyword arguments.

Example::

    orchestrator_called.send(sender=self.__class__, orchestrator=self.orchestrator, request=request, args=args, kwargs=kwargs)
"""

orchestration_run_queued = Signal()
"""
Sent when a run is recorded, ``pending``, and its execution is queued.

Arguments:
    run (OrchestrationRun): The run.

Example::

    orchestration_run_queued.send(sender=queue_execute_orchestration_run, run=run)
"""

orchestration_run_started = Signal()
"""
Sent when a worker starts to execute a run, whose status is now ``running``.

Arguments:
    run (OrchestrationRun): The run.

Example::

    orchestration_run_started.send(sender=execute_run, run=run)
"""

orchestration_step_started = Signal()
"""
Sent when a step's LLMClient is about to be called.

Arguments:
    run (OrchestrationRun): The run.
    step (OrchestrationStep): The step, whose ``status`` is ``running``.

Example::

    orchestration_step_started.send(sender=self.__class__, run=run, step=step)
"""

orchestration_step_succeeded = Signal()
"""
Sent when a step's LLMClient has answered.

Arguments:
    run (OrchestrationRun): The run.
    step (OrchestrationStep): The step, whose ``status`` is ``succeeded``.

Example::

    orchestration_step_succeeded.send(sender=self.__class__, run=run, step=step)
"""

orchestration_step_failed = Signal()
"""
Sent when a step failed: its LLMClient didn't answer, a budget was used up, or its worker stopped.

Arguments:
    run (OrchestrationRun): The run.
    step (OrchestrationStep): The step, whose ``status`` is ``failed``.

Example::

    orchestration_step_failed.send(sender=self.__class__, run=run, step=step)
"""

orchestration_plan_changed = Signal()
"""
Sent when a ``supervisor`` run's plan changes: its planner wrote or revised it, or one of its steps started or ended.

It is sent in the transaction that saves the plan. ``orchestration_step_succeeded`` comes earlier, before the plan says so.

Arguments:
    run (OrchestrationRun): The run, whose ``plan`` is the new one.

Example::

    orchestration_plan_changed.send(sender=save_plan, run=run)
"""

orchestration_run_waiting = Signal()
"""
Sent when a run stops to ask the person who started it a question.

Arguments:
    run (OrchestrationRun): The run, whose ``question`` says what it asks.

Example::

    orchestration_run_waiting.send(sender=ask_person, run=run)
"""

orchestration_run_answered = Signal()
"""
Sent when a waiting run gets the answer to its question, and goes on.

Arguments:
    run (OrchestrationRun): The run, whose status is ``running`` again.

Example::

    orchestration_run_answered.send(sender=answer_run, run=run)
"""

orchestration_run_finished = Signal()
"""
Sent when a run ends, with its final status: ``succeeded``, ``failed``, ``cancelled`` or ``max_iterations_exceeded``.

Arguments:
    run (OrchestrationRun): The run, whose ``status``, ``result``, ``error_message`` and
        ``iteration_count`` are final.

Example::

    orchestration_run_finished.send(sender=finish, run=run)
"""
