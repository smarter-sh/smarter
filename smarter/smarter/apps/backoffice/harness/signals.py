"""
The harness's Django signals: what happens to a prompt, from the person's message to the answer.

A receiver of these signals can follow, measure or react to every prompt that Smarter runs, without a change to the
harness. They are sent in the prompt's own process and in this order:

- **the prompt**: ``prompt_started``, then ``prompt_prepared`` once its budgets, Guardrails and tools are settled, and
  always ``prompt_finished``. ``prompt_answered_locally`` reports an answer that Smarter wrote rather than the LLM,
  ``prompt_paused`` and ``prompt_resumed`` a prompt that waits for a person, and ``chat_response_failure`` one that
  failed;
- **its requests**: ``chat_request`` and ``chat_response`` for each request to the LLM, ``llm_request_retried`` for one
  that the model rejected and that was sent again, and ``llm_context_compacted`` and ``llm_context_compaction_failed``
  for a long conversation;
- **its tools**: ``llm_tool_presented`` for each tool offered, ``llm_tool_round_started`` and
  ``llm_tool_round_finished`` around each round of calls, and for each call ``llm_tool_requested``,
  ``chat_tool_called`` and ``llm_tool_responded``;
- **its answer**: ``prompt_cache_hit``, ``prompt_cache_stored`` and ``side_by_side_offered``.

A receiver runs before the prompt continues, so a slow one delays the answer: queue a Celery task for anything that
takes time. Several signals carry the conversation, which is private to its person: never log it.

The harness's own receivers (:mod:`smarter.apps.backoffice.harness.receivers`) write each signal to the log.
"""

from django.dispatch import Signal

from smarter.apps.backoffice.llmtool.approvals.context import WAITS_FOR_APPROVER

# ------------------------------------------------------------------------------
# The prompt.
# ------------------------------------------------------------------------------

prompt_started = Signal()
"""
Signal sent when the harness starts a prompt, before it checks anything.

**Arguments**

- ``prompt`` (Prompt): The prompt, or None.
- ``data`` (Union[dict, list]): The request's payload, which holds the person's message, so it is private to them.

Example::

    prompt_started.send(sender=self.harness, prompt=self.prompt, data=self.data)
"""

prompt_prepared = Signal()
"""
Signal sent when a prompt is ready for the LLM: its budgets and input Guardrails allow it, and its tools are chosen.

**Arguments**

- ``prompt`` (Prompt): The prompt, or None.
- ``model`` (str): The model that is asked.
- ``function_names`` (list[str]): The functions of the tools that the first request offers.
- ``is_resumed`` (bool): Whether the prompt continues one that paused.

Example::

    prompt_prepared.send(
        sender=self.prepare_tools, prompt=self.prompt, model="gpt-6-luna", function_names=["get_weather"], is_resumed=False
    )
"""

prompt_answered_locally = Signal()
"""
Signal sent when Smarter writes the prompt's answer, rather than the LLM.

**Arguments**

- ``prompt`` (Prompt): The prompt, or None.
- ``answered_by`` (str): What answered: :data:`ANSWERED_BY_CACHE`, :data:`ANSWERED_BY_INTERVIEW`,
  :data:`ANSWERED_BY_GUARDRAIL`, :data:`ANSWERED_BY_BUDGET` or :data:`ANSWERED_BY_APPROVAL`.

Example::

    prompt_answered_locally.send(sender=self.answer_without_llm, prompt=self.prompt, answered_by="budget")
"""

ANSWERED_BY_CACHE = "cache"
"""The ``answered_by`` of :data:`prompt_answered_locally`: the answer to the conversation's first message was cached."""

ANSWERED_BY_INTERVIEW = "interview"
"""The ``answered_by`` of :data:`prompt_answered_locally`: the LLMClient's Interview asked its next step, or gave its result."""

ANSWERED_BY_GUARDRAIL = "guardrail"
"""The ``answered_by`` of :data:`prompt_answered_locally`: an input Guardrail blocked the message."""

ANSWERED_BY_BUDGET = "budget"
"""The ``answered_by`` of :data:`prompt_answered_locally`: a budget forbids more charges."""

ANSWERED_BY_APPROVAL = "approval"
"""The ``answered_by`` of :data:`prompt_answered_locally`: a tool call still waits for an approver, or was just cancelled."""

prompt_paused = Signal()
"""
Signal sent when a prompt ends its request while something waits for a person, so the LLM has not answered yet.

**Arguments**

- ``prompt`` (Prompt): The prompt, or None.
- ``waits_for`` (str): What it waits for: :data:`WAITS_FOR_USER`, :data:`WAITS_FOR_ANSWER`, or ``WAITS_FOR_APPROVER``
  (``approver``) for an approver, who must allow or deny a tool call.

Example::

    prompt_paused.send(sender=self.announce_pause, prompt=self.prompt, waits_for="approver")
"""

WAITS_FOR_USER = "user"
"""The ``waits_for`` of :data:`prompt_paused`: the person must allow or deny a tool call."""

WAITS_FOR_ANSWER = "answer"
"""The ``waits_for`` of :data:`prompt_paused`: the person must answer a question of the LLM's."""

prompt_resumed = Signal()
"""
Signal sent when a prompt continues one that paused for a tool call, before the call runs or is declined.

The answer to a question of the LLM's is an ordinary message, so it starts a prompt of its own and doesn't send this.

**Arguments**

- ``prompt`` (Prompt): The prompt, or None.
- ``decision`` (str): The person's or the approver's decision: ``allow`` or ``deny``.

Example::

    prompt_resumed.send(sender=self.continue_prompt, prompt=self.prompt, decision="allow")
"""

chat_response_failure = Signal()
"""
Signal sent when a prompt fails, with the provider's error or Smarter's.

:data:`prompt_finished` follows it.

**Arguments**

- ``prompt`` (Prompt): The prompt, or None.
- ``iteration`` (int): The number of the request that failed, as in :data:`chat_request`.
- ``exception`` (Exception): What was raised.
- ``client_error`` (bool): Whether the request is at fault, e.g. the provider answered with a 4xx.
- ``request_meta_data`` (Optional[dict]): The request's settings, and the person's message.
- ``first_iteration`` (Optional[dict]): The first request and its response.
- ``second_iteration`` (Optional[dict]): The last tool round's request and its response.
- ``messages`` (Optional[list]): The conversation's messages.
- ``stack_trace`` (str): The exception's stack trace.

Example::

    chat_response_failure.send(
        sender=self.harness, prompt=self.prompt, iteration=1, exception=e, client_error=True, stack_trace=stack_trace
    )
"""

prompt_finished = Signal()
"""
Signal sent when the harness has finished a prompt, whether it was answered, paused or failed.

It is always the last one.

**Arguments**

- ``prompt`` (Prompt): The prompt, or None.
- ``request`` (Optional[dict]): The prompt's first request to the LLM, or None if none was sent.
- ``response`` (Optional[dict]): The response that the client gets.
- ``messages`` (Optional[list]): The conversation's messages, which are private to its person.

Example::

    prompt_finished.send(
        sender=self.harness, prompt=self.prompt, request=request, response=completion, messages=self.messages
    )
"""

# ------------------------------------------------------------------------------
# The requests to the LLM.
# ------------------------------------------------------------------------------

llm_provider_initialized = Signal()
"""
Signal sent when a harness is created for a Provider.

Its sender is the harness, and it has no other arguments.

Example::

    llm_provider_initialized.send(sender=self)
"""

chat_request = Signal()
"""
Signal sent for each request of a prompt to the LLM: the first, and one for each round of tool results.

**Arguments**

- ``prompt`` (Prompt): The prompt, or None.
- ``iteration`` (int): The request's number in the prompt: 1 for the first.
- ``data`` (dict): The request's body, which holds the conversation.

Example::

    chat_request.send(sender=self.harness, prompt=self.prompt, iteration=1, data=request)
"""

chat_response = Signal()
"""
Signal sent for each response of a prompt, once it is recorded and charged.

Smarter's own answers are included.

**Arguments**

- ``prompt`` (Prompt): The prompt, or None.
- ``iteration`` (int): The number of the request that it answers, as in :data:`chat_request`.
- ``request`` (dict): The request's body.
- ``response`` (dict): The response's body.
- ``messages`` (Optional[list]): The conversation's messages.

Example::

    chat_response.send(
        sender=self.harness, prompt=self.prompt, iteration=1, request=request, response=response, messages=self.messages
    )
"""

llm_request_retried = Signal()
"""
Signal sent when a model rejects a prompt's request, and the harness changes the request and sends it again.

See :mod:`smarter.apps.backoffice.harness.base.completions`.

**Arguments**

- ``provider_name`` (Optional[str]): The Provider's name.
- ``model`` (str): The model that rejected the request.
- ``parameter`` (str): What it rejected: ``temperature``, ``reasoning_effort`` or ``tools``.
- ``retry`` (str): How the request is sent again: :data:`RETRY_DEFAULT_TEMPERATURE`, :data:`RETRY_SUPPORTED_EFFORT`,
  :data:`RETRY_NO_REASONING`, :data:`RETRY_WITHOUT_TOOLS`, :data:`RETRY_WITHOUT_QUESTIONS` or
  :data:`RETRY_WITHOUT_IMAGES`.

Example::

    llm_request_retried.send(
        sender=self.learn_from_rejection, provider_name="openai", model="gpt-6-luna", parameter="temperature",
        retry="default_temperature",
    )
"""

RETRY_DEFAULT_TEMPERATURE = "default_temperature"
"""The ``retry`` of :data:`llm_request_retried`: sent again without its temperature, at the model's default."""

RETRY_SUPPORTED_EFFORT = "supported_reasoning_effort"
"""The ``retry`` of :data:`llm_request_retried`: sent again, once the model's supported reasoning efforts are known."""

RETRY_NO_REASONING = "no_reasoning"
"""The ``retry`` of :data:`llm_request_retried`: sent again with reasoning effort ``none``, so that the model uses tools."""

RETRY_WITHOUT_TOOLS = "without_tools"
"""The ``retry`` of :data:`llm_request_retried`: sent again without its tools, which the model can't use."""

RETRY_WITHOUT_QUESTIONS = "without_questions"
"""The ``retry`` of :data:`llm_request_retried`: sent again without the tools with which the LLM asks questions."""

RETRY_WITHOUT_IMAGES = "without_images"
"""The ``retry`` of :data:`llm_request_retried`: sent again without its images, which the model can't read."""

llm_context_compacted = Signal()
"""
Signal sent when the harness compacts a long conversation before a request.

The harness cleared old tool results, had the LLM summarize the older turns, or both. See
:mod:`smarter.apps.backoffice.harness.base.compaction`. The arguments are counts and names, never the conversation's
text or its summary.

**Arguments**

- ``provider_name`` (Optional[str]): The Provider's name.
- ``model`` (str): The model of the request that was compacted.
- ``prompt_id`` (Optional[int]): The chat session's Prompt id.
- ``trigger`` (str): Why: ``threshold``, before the request passed its share of the limit, or ``overflow``, after the
  model rejected it as too long.
- ``tokens_before`` (int): The request's estimated tokens before the compaction.
- ``tokens_after`` (int): Its estimated tokens after.
- ``summarized_messages`` (int): How many messages the summary covers in all, or 0.
- ``cleared_results`` (int): How many tool results the requests send cleared.

Example::

    llm_context_compacted.send(
        sender=self.compact_context, provider_name="openai", model="gpt-6-luna", prompt_id=42, trigger="threshold",
        tokens_before=27410, tokens_after=9120, summarized_messages=38, cleared_results=4,
    )
"""

llm_context_compaction_failed = Signal()
"""
Signal sent when the harness fails to summarize a long conversation, e.g. the provider rejected the summary's request.

The request is sent anyway: its oldest turns are cut, as they were before compaction existed.

**Arguments**

- ``provider_name`` (Optional[str]): The Provider's name.
- ``model`` (str): The model that was to write the summary.
- ``prompt_id`` (Optional[int]): The chat session's Prompt id.
- ``error`` (str): Why it failed: the exception's class and the provider's message.
"""

# ------------------------------------------------------------------------------
# The tools.
# ------------------------------------------------------------------------------

llm_tool_presented = Signal()
"""
Signal sent for each tool that the harness offers the LLM.

**Arguments**

- ``tool`` (dict): The tool's definition, as OpenAI's api describes it.
- ``plugin`` (Optional[PluginBase]): The plugin whose tool it is, or None for any other tool.

Example::

    llm_tool_presented.send(sender=self.offer_toolkit, tool=tool, plugin=None)
"""

llm_tool_round_started = Signal()
"""
Signal sent when the LLM has called tools, before the harness runs any of the round's calls.

**Arguments**

- ``prompt`` (Prompt): The prompt, or None.
- ``tool_round`` (int): The round's number since the person's message: 1 for the first.
- ``function_names`` (list[str]): The functions that the LLM called, in its order.

Example::

    llm_tool_round_started.send(
        sender=self.run_tool_rounds, prompt=self.prompt, tool_round=1, function_names=["get_weather"]
    )
"""

llm_tool_round_finished = Signal()
"""
Signal sent when every call of a tool round is answered, before the results are sent to the LLM.

A round that pauses sends it from the prompt that resumes the round.

**Arguments**

- ``prompt`` (Prompt): The prompt, or None.
- ``tool_round`` (int): The round's number, as in :data:`llm_tool_round_started`.

Example::

    llm_tool_round_finished.send(sender=self.run_tool_rounds, prompt=self.prompt, tool_round=1)
"""

llm_tool_rounds_exhausted = Signal()
"""
Signal sent when the LLM still calls tools after the last round that may offer them.

The limit is ``smarter_settings.max_tool_rounds``, or the larger number that one of the prompt's toolkits needs. The next
request offers no tools, so that the LLM must answer.

**Arguments**

- ``prompt`` (Prompt): The prompt, or None.
- ``tool_rounds`` (int): How many requests offered tools.

Example::

    llm_tool_rounds_exhausted.send(sender=self.run_tool_rounds, prompt=self.prompt, tool_rounds=5)
"""

llm_tool_requested = Signal()
"""
Signal sent when the LLM calls a tool, before the harness runs it.

**Arguments**

- ``prompt`` (Prompt): The prompt, or None.
- ``tool_call`` (dict): The LLM's tool call, whose arguments come from the conversation, so they are private to its
  person.
- ``tool_name`` (str): The tool's name as people know it, e.g. a plugin's.

Example::

    llm_tool_requested.send(
        sender=self.process_tool_call, prompt=self.prompt, tool_call=tool_call.model_dump(), tool_name="stackademy_sql"
    )
"""

chat_tool_called = Signal()
"""
Signal sent when a tool that the LLM called has run, before the call is charged and recorded.

**Arguments**

- ``prompt`` (Prompt): The prompt, or None.
- ``plugin`` (Optional[PluginMeta]): The plugin that answered the call, or None for any other tool.
- ``function_name`` (str): The function that the LLM called.
- ``function_args`` (dict): Its arguments, which come from the conversation.
- ``request`` (Optional[dict]): The request whose response called the tool.
- ``response`` (Optional[dict]): That response.

Example::

    chat_tool_called.send(
        sender=self.harness, prompt=self.prompt, function_name="get_weather", function_args=args
    )
"""

chat_plugin_called = Signal()
"""
Signal sent when a plugin has answered one of the LLM's tool calls, before the plugin is charged.

**Arguments**

- ``prompt`` (Prompt): The prompt, or None.
- ``plugin`` (PluginMeta): The plugin.
- ``input_text`` (str): The person's message.

Example::

    chat_plugin_called.send(
        sender=self.handle_plugin_called, prompt=self.prompt, plugin=plugin.plugin_meta, input_text=self.input_text
    )
"""

llm_tool_responded = Signal()
"""
Signal sent when a tool that the LLM called has answered.

**Arguments**

- ``prompt`` (Prompt): The prompt, or None.
- ``tool_call`` (dict): The LLM's tool call, as in :data:`llm_tool_requested`.
- ``tool_response`` (str): What the LLM is given, which is as private as the arguments.
- ``tool_name`` (str): The tool's name as people know it.

Example::

    llm_tool_responded.send(
        sender=self.process_tool_call,
        prompt=self.prompt,
        tool_call=tool_call.model_dump(),
        tool_response=function_response,
        tool_name="stackademy_sql",
    )
"""

llm_tool_confirmation_requested = Signal()
"""
Signal sent when a tool call waits for the person to allow or deny it.

**Arguments**

- ``prompt`` (Prompt): The prompt, or None.
- ``tool_call_id`` (str): The id of the LLM's tool call.
- ``server`` (str): The name of the resource whose tool the LLM called, e.g. its MCPClient's.
- ``tool`` (str): The tool's name as people know it.

Example::

    llm_tool_confirmation_requested.send(
        sender=self.harness, prompt=self.prompt, tool_call_id="call_1", server="github", tool="create_issue"
    )
"""

llm_tool_confirmation_answered = Signal()
"""
Signal sent when a tool call that waited is allowed, denied or declined.

**Arguments**

- ``prompt`` (Prompt): The prompt, or None.
- ``tool_call_id`` (str): The id of the LLM's tool call.
- ``tool`` (str): The tool's name as people know it.
- ``decision`` (str): ``allow``, ``deny``, or ``declined`` when the person sent a new message instead.

Example::

    llm_tool_confirmation_answered.send(
        sender=self.harness, prompt=self.prompt, tool_call_id="call_1", tool="create_issue", decision="allow"
    )
"""

llm_tool_refused = Signal()
"""
Signal sent when the harness refuses one of the LLM's tool calls, rather than running it.

**Arguments**

- ``prompt`` (Prompt): The prompt, or None.
- ``function_name`` (str): The function that the LLM called.
- ``reason`` (str): Why: :data:`TOOL_REFUSED_NOT_OFFERED`, a function that no toolkit offered in the prompt, which then
  fails it; :data:`TOOL_REFUSED_WITHDRAWN`, a tool withdrawn after a tool's result, which its toolkit refuses; or
  :data:`TOOL_REFUSED_BUDGET`, a budget that forbids charges to the tool's resource.

Example::

    llm_tool_refused.send(
        sender=self.process_tool_call, prompt=self.prompt, function_name="remember", reason="withdrawn"
    )
"""

TOOL_REFUSED_NOT_OFFERED = "not_offered"
"""The reason of :data:`llm_tool_refused` for a function that no toolkit offered in the prompt."""

TOOL_REFUSED_WITHDRAWN = "withdrawn"
"""The reason of :data:`llm_tool_refused` for a tool that its toolkit withdrew after a tool's result."""

TOOL_REFUSED_BUDGET = "budget"
"""The reason of :data:`llm_tool_refused` for a tool whose resource a budget forbids charges to."""

llm_tools_withdrawn = Signal()
"""
Signal sent when a toolkit withdraws some of its tools, because a tool's result entered the thread.

The prompt's later requests don't offer them. See :class:`~smarter.apps.backoffice.llmtool.toolkit.WithdrawsTools`.

**Arguments**

- ``prompt`` (Prompt): The prompt, or None.
- ``function_names`` (list[str]): The functions whose tools left the requests, e.g. ``["remember"]``.

Example::

    llm_tools_withdrawn.send(sender=self.withdraw_tools_after_results, prompt=self.prompt, function_names=["remember"])
"""

# ------------------------------------------------------------------------------
# The answer.
# ------------------------------------------------------------------------------

prompt_cache_hit = Signal()
"""
Signal sent when the first message of a conversation is answered from the prompt cache, without the LLM.

**Arguments**

- ``prompt`` (Prompt): The prompt, or None.

Example::

    prompt_cache_hit.send(sender=self.handle_prompt_cache_lookup, prompt=self.prompt)
"""

prompt_cache_stored = Signal()
"""
Signal sent when the answer to the first message of a conversation is cached.

The next conversation that opens with the same message gets the same answer.

**Arguments**

- ``prompt`` (Prompt): The prompt, or None.

Example::

    prompt_cache_stored.send(sender=self.handle_prompt_cache_store, prompt=self.prompt)
"""

side_by_side_offered = Signal()
"""
Signal sent when the LLMClient's side-by-side A/B test pairs the prompt's answer with a variant's.

**Arguments**

- ``prompt`` (Prompt): The prompt.
- ``experiment`` (str): The experiment's name.
- ``variant`` (str): The variant that answered beside the control.
- ``model`` (str): The model that answered for the variant.

Example::

    side_by_side_offered.send(
        sender=self.offer_side_by_side, prompt=self.prompt, experiment="tone", variant="b", model="claude-haiku-5-5"
    )
"""

__all__ = [
    "ANSWERED_BY_APPROVAL",
    "ANSWERED_BY_BUDGET",
    "ANSWERED_BY_CACHE",
    "ANSWERED_BY_GUARDRAIL",
    "ANSWERED_BY_INTERVIEW",
    "RETRY_DEFAULT_TEMPERATURE",
    "RETRY_NO_REASONING",
    "RETRY_SUPPORTED_EFFORT",
    "RETRY_WITHOUT_IMAGES",
    "RETRY_WITHOUT_QUESTIONS",
    "RETRY_WITHOUT_TOOLS",
    "TOOL_REFUSED_BUDGET",
    "TOOL_REFUSED_NOT_OFFERED",
    "TOOL_REFUSED_WITHDRAWN",
    "WAITS_FOR_ANSWER",
    "WAITS_FOR_APPROVER",
    "WAITS_FOR_USER",
    "chat_plugin_called",
    "chat_request",
    "chat_response",
    "chat_response_failure",
    "chat_tool_called",
    "llm_context_compacted",
    "llm_context_compaction_failed",
    "llm_provider_initialized",
    "llm_request_retried",
    "llm_tool_confirmation_answered",
    "llm_tool_confirmation_requested",
    "llm_tool_presented",
    "llm_tool_refused",
    "llm_tool_requested",
    "llm_tool_responded",
    "llm_tool_round_finished",
    "llm_tool_round_started",
    "llm_tool_rounds_exhausted",
    "llm_tools_withdrawn",
    "prompt_answered_locally",
    "prompt_cache_hit",
    "prompt_cache_stored",
    "prompt_finished",
    "prompt_paused",
    "prompt_prepared",
    "prompt_resumed",
    "prompt_started",
    "side_by_side_offered",
]
