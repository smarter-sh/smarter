"""
The signals that the guardrail app sends, e.g. for a receiver that notifies reviewers.

- :data:`guardrail_called`: a request to a guardrail's REST api;
- :data:`guardrail_triggered`: a guardrail found something;
- :data:`guardrail_blocked`, :data:`guardrail_escalated`: what a triggered guardrail did, sent after
  ``guardrail_triggered``;
- :data:`guardrail_failed`: a guardrail could not run.

The app's own receivers, in :mod:`smarter.apps.backoffice.guardrail.receivers`, log each of them. The ``stage`` argument
of a signal is ``input``, ``output``, ``tool``, ``definition`` or ``arguments``.

.. note::

    **Experimental.** The Guardrail was designed and coded by Claude Code (Anthropic's Claude Opus 5.5), with Lawrence
    McDaniel as co-author. It is experimental, and will be documented.
"""

from django.dispatch import Signal

guardrail_called = Signal()
"""
Sent when a request reads, evaluates or deletes a Guardrail through the REST api.

:param guardrail: The Guardrail.
:param request: The HTTP request.
"""

guardrail_triggered = Signal()
"""
Sent for each finding of a guardrail, whatever its action, in monitor mode too.

:param guardrail: The Guardrail.
:param stage: The stage it ran on.
:param disposition: What it did, a :class:`~smarter.apps.backoffice.guardrail.models.GuardrailDisposition` value.
:param event: The recorded event, or None, e.g. for a dry run.
"""

guardrail_blocked = Signal()
"""
Sent when a guardrail triggers, and blocks.

A guardrail that blocks because it failed to run sends :data:`guardrail_failed` instead, with ``fail_closed``.

:param guardrail: The Guardrail.
:param stage: The stage it ran on.
:param message: The message returned to the user.
:param event: The recorded event, or None, e.g. for a dry run.
"""

guardrail_escalated = Signal()
"""
Sent when a guardrail escalates to human review.

Connect a receiver to notify the reviewers, e.g. by email:

.. code-block:: python

    @receiver(guardrail_escalated)
    def notify_reviewers(sender, guardrail, stage, event=None, **kwargs):
        send_email(subject=f"{guardrail.name} escalated a prompt")

:param guardrail: The Guardrail.
:param stage: The stage it ran on.
:param event: The recorded event, which awaits review, or None, e.g. for a dry run.
"""

guardrail_failed = Signal()
"""
Sent when a guardrail fails to run, e.g. because its LLM provider is unavailable.

:param guardrail: The Guardrail.
:param stage: The stage it ran on.
:param error: A description of the error.
:param fail_closed: Whether the failure blocked the prompt.
"""
