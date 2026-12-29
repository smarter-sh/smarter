"""The Interview app's Django signal, which :mod:`smarter.apps.frontoffice.interview.receivers` writes to the log."""

from django.dispatch import Signal

interview_turn_answered = Signal()
"""
Sent when an LLMClient's Interview answers a prompt itself, with its next step or its result, without the LLM.

**Arguments**

- ``prompt`` (Prompt): the chat session, or None.
- ``step`` (str): the name of the step that the answer asks, or None when it shows the Interview's result.

.. code-block:: python

    interview_turn_answered.send(sender=self.record_step, prompt=self.harness.prompt, step="choose_size")
"""
