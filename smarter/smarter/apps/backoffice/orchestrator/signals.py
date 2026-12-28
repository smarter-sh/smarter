"""
Signals of the orchestrator app.

They announce the requests to an Orchestrator's api, and each stage of a run. A run is queued by
:func:`smarter.apps.backoffice.orchestrator.tasks.queue.queue_execute_orchestration_run`, and then executed in a Celery
worker by :func:`smarter.apps.backoffice.orchestrator.runtime.execute_run`. With its signals, the platform can observe a
run without polling its status, e.g. to notify the user who started it. The receivers in
:mod:`smarter.apps.backoffice.orchestrator.receivers` log the runs, and report them in the conversations that started
them.

.. code-block:: python

    from django.dispatch import receiver
    from smarter.apps.backoffice.orchestrator.signals import orchestration_run_finished

    @receiver(orchestration_run_finished)
    def notify(sender, run, **kwargs):
        ...
"""

from django.dispatch import Signal

orchestrator_called = Signal()
"""
Sent when a request to an Orchestrator is about to be handled, after it was authorized and charged.

:param orchestrator: The :class:`~smarter.apps.backoffice.orchestrator.models.Orchestrator`.
:param request: The HTTP request.
:param data: The request's parsed body.
:param args: The positional arguments of the view.
:param kwargs: The keyword arguments of the view.

.. code-block:: python

    orchestrator_called.send(
        sender=self.__class__, orchestrator=self.orchestrator, request=request, data=self.data, args=args, kwargs=kwargs
    )
"""

orchestration_run_queued = Signal()
"""
Sent when a run is recorded, ``pending``, and its execution is queued.

:param run: The :class:`~smarter.apps.backoffice.orchestrator.models.OrchestrationRun`.

.. code-block:: python

    orchestration_run_queued.send(sender=queue_execute_orchestration_run, run=run)
"""

orchestration_run_started = Signal()
"""
Sent when a worker starts to execute a run, whose status is now ``running``.

:param run: The :class:`~smarter.apps.backoffice.orchestrator.models.OrchestrationRun`.

.. code-block:: python

    orchestration_run_started.send(sender=execute_run, run=run)
"""

orchestration_step_started = Signal()
"""
Sent when a step's LLMClient is about to be called.

:param run: The :class:`~smarter.apps.backoffice.orchestrator.models.OrchestrationRun`.
:param step: The :class:`~smarter.apps.backoffice.orchestrator.models.OrchestrationStep`, whose ``status`` is
    ``running``.

.. code-block:: python

    orchestration_step_started.send(sender=self.__class__, run=run, step=step)
"""

orchestration_step_succeeded = Signal()
"""
Sent when a step's LLMClient has answered.

:param run: The :class:`~smarter.apps.backoffice.orchestrator.models.OrchestrationRun`.
:param step: The :class:`~smarter.apps.backoffice.orchestrator.models.OrchestrationStep`, whose ``status`` is
    ``succeeded``.

.. code-block:: python

    orchestration_step_succeeded.send(sender=self.__class__, run=run, step=step)
"""

orchestration_step_failed = Signal()
"""
Sent when a step failed: its LLMClient didn't answer, a budget was used up, or its worker stopped.

:param run: The :class:`~smarter.apps.backoffice.orchestrator.models.OrchestrationRun`.
:param step: The :class:`~smarter.apps.backoffice.orchestrator.models.OrchestrationStep`, whose ``status`` is
    ``failed``.

.. code-block:: python

    orchestration_step_failed.send(sender=self.__class__, run=run, step=step)
"""

orchestration_plan_changed = Signal()
"""
Sent when the plan of a ``supervisor`` run changes.

The planner wrote or revised the plan, or one of its steps started or ended. It is sent in the transaction that saves
the plan. ``orchestration_step_succeeded`` is sent earlier, before the plan records the step's success.

:param run: The :class:`~smarter.apps.backoffice.orchestrator.models.OrchestrationRun`, whose ``plan`` is the new one.

.. code-block:: python

    orchestration_plan_changed.send(sender=save_plan, run=run)
"""

orchestration_run_waiting = Signal()
"""
Sent when a run stops to ask the user who started it a question.

:param run: The :class:`~smarter.apps.backoffice.orchestrator.models.OrchestrationRun`, whose ``question`` is the
    question.

.. code-block:: python

    orchestration_run_waiting.send(sender=ask_person, run=run)
"""

orchestration_run_answered = Signal()
"""
Sent when a waiting run gets the answer to its question, and resumes.

:param run: The :class:`~smarter.apps.backoffice.orchestrator.models.OrchestrationRun`, whose status is ``running``
    again.

.. code-block:: python

    orchestration_run_answered.send(sender=answer_run, run=run)
"""

orchestration_run_finished = Signal()
"""
Sent when a run ends.

Its final status is ``succeeded``, ``failed``, ``cancelled`` or ``max_iterations_exceeded``.

:param run: The :class:`~smarter.apps.backoffice.orchestrator.models.OrchestrationRun`, whose ``status``, ``result``,
    ``error_message`` and ``iteration_count`` are final.

.. code-block:: python

    orchestration_run_finished.send(sender=finish, run=run)
"""
