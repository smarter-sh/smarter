# pylint: disable=W0613,C0115
"""Signals for prompt app."""

from django.dispatch import Signal

# chat completion (aka text completion) signals
chat_request = Signal()
chat_response = Signal()
chat_tool_called = Signal()
chat_plugin_called = Signal()
chat_response_failure = Signal()

llm_provider_initialized = Signal()
llm_tool_presented = Signal()
llm_tool_requested = Signal()
llm_tool_responded = Signal()
llm_tool_confirmation_requested = Signal()
llm_tool_confirmation_answered = Signal()

llm_tool_refused = Signal()
"""
Signal sent when the harness refuses one of the LLM's tool calls, rather than running it.

Arguments:
    prompt (Prompt): The prompt, or None.
    function_name (str): The function that the LLM called.
    reason (str): Why: :data:`TOOL_REFUSED_NOT_OFFERED`, a function that no toolkit offered in the prompt, which then
        fails it; :data:`TOOL_REFUSED_WITHDRAWN`, a tool withdrawn after a tool's result, which its toolkit refuses;
        or :data:`TOOL_REFUSED_BUDGET`, a budget that forbids charges to the tool's resource.

Example::

    llm_tool_refused.send(sender=self.process_tool_call, prompt=self.prompt, function_name="remember", reason="withdrawn")
"""

llm_tool_rounds_exhausted = Signal()
"""
Signal sent when the LLM still calls tools after ``smarter_settings.max_tool_rounds`` requests offered them, so the.

last request offers none and the LLM must answer.

Arguments:
    prompt (Prompt): The prompt, or None.
    tool_rounds (int): How many requests offered tools.

Example::

    llm_tool_rounds_exhausted.send(sender=self.run_tool_rounds, prompt=self.prompt, tool_rounds=5)
"""

llm_tools_withdrawn = Signal()
"""
Signal sent when a toolkit withdraws some of its tools from the prompt's requests, once a tool's result entered the.

thread. See :class:`~smarter.apps.backoffice.llmtool.toolkit.WithdrawsTools`.

Arguments:
    prompt (Prompt): The prompt, or None.
    function_names (list[str]): The functions whose tools left the requests, e.g. ``["remember"]``.

Example::

    llm_tools_withdrawn.send(sender=self.withdraw_tools_after_results, prompt=self.prompt, function_names=["remember"])
"""

# prompt signals
prompt_started = Signal()
prompt_finished = Signal()
prompt_session_invoked = Signal()
prompt_config_invoked = Signal()

prompt_cache_hit = Signal()
"""
Signal sent when the first message of a conversation is answered from the prompt cache, without the LLM.

Arguments:
    prompt (Prompt): The prompt, or None.

Example::

    prompt_cache_hit.send(sender=self.handle_prompt_cache_lookup, prompt=self.prompt)
"""

prompt_cache_stored = Signal()
"""
Signal sent when the answer to the first message of a conversation is cached, for the next conversation that opens.

with the same message.

Arguments:
    prompt (Prompt): The prompt, or None.

Example::

    prompt_cache_stored.send(sender=self.handle_prompt_cache_store, prompt=self.prompt)
"""

interview_turn_answered = Signal()
"""
Signal sent when the LLMClient's Interview answers the prompt with its next step, or with its result, without the LLM.

Arguments:
    prompt (Prompt): The prompt, or None.
    step (Optional[str]): The name of the step that the answer asks, or None when it shows the Interview's result.

Example::

    interview_turn_answered.send(sender=self.record_interview_step, prompt=self.prompt, step="choose_size")
"""

side_by_side_offered = Signal()
"""
Signal sent when the LLMClient's side-by-side A/B test pairs the prompt's answer with a variant's.

Arguments:
    prompt (Prompt): The prompt.
    experiment (str): The experiment's name.
    variant (str): The variant that answered beside the control.
    model (str): The model that answered for the variant.

Example::

    side_by_side_offered.send(
        sender=self.offer_side_by_side, prompt=self.prompt, experiment="tone", variant="b", model="claude-haiku-5-5"
    )
"""

TOOL_REFUSED_NOT_OFFERED = "not_offered"
"""The reason of :data:`llm_tool_refused` for a function that no toolkit offered in the prompt."""

TOOL_REFUSED_WITHDRAWN = "withdrawn"
"""The reason of :data:`llm_tool_refused` for a tool that its toolkit withdrew after a tool's result."""

TOOL_REFUSED_BUDGET = "budget"
"""The reason of :data:`llm_tool_refused` for a tool whose resource a budget forbids charges to."""
