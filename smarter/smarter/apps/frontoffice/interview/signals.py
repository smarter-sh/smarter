"""The Interview app's Django signals."""

from django.dispatch import Signal

interview_turn_answered = Signal()
"""
Signal sent when the LLMClient's Interview answers the prompt with its next step, or with its result, without the LLM.

Arguments:
    prompt (Prompt): The prompt, or None.
    step (Optional[str]): The name of the step that the answer asks, or None when it shows the Interview's result.

Example::

    interview_turn_answered.send(sender=self.record_step, prompt=self.harness.prompt, step="choose_size")
"""
