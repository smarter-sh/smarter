"""
Change a chat completions request to what its model accepts, before it is sent.

:func:`apply_model_quirks` is called on every request that Smarter sends to an OpenAI-compatible api: by the chat
providers, by the Guardrails' LLM judge, and by the workbench's view of the request that a prompt sent. It applies
the rules that are known before the request goes out, from the sets of :mod:`.known_models`, which hold what the
capability table says and what the process has learned from the vendor's errors since it started. Its docstring
lists the rules, in the order in which they apply: each one may change what the next one sees, e.g. removing a
request's tools means that the reasoning effort no longer has to be 'none' for them.

The rules change the request in place, and applying them twice changes nothing more, so a caller may apply them
again after it learns something from an error, and retry. The sets are read through the :mod:`.known_models` module
at each call, never imported by name, so that a test that replaces one with ``patch.object`` changes what this
function sees.
"""

from typing import Optional

from smarter.lib.openai.model_quirks import known_models
from smarter.lib.openai.model_quirks.const import (
    REASONING_EFFORT_KEY,
    REASONING_EFFORT_NONE,
    TEMPERATURE_KEY,
    TOOL_KEYS,
    TOOLS_KEY,
)
from smarter.lib.typing import SmarterDictType


def apply_model_quirks(completions_kwargs: SmarterDictType, model: Optional[str]) -> SmarterDictType:
    """
    Change a chat completions request body, in place, to what the model accepts.

    These are the rules that are known before the request is sent, in this order:

    - a request with tools, to a model in :data:`~.known_models.TOOLS_UNSUPPORTED_MODELS`, is sent without its
      tools, tool_choice and parallel_tool_calls.
    - a request with tools, to a model in :data:`~.known_models.TOOLS_REQUIRE_NO_REASONING_MODELS`, sets
      reasoning_effort to 'none'.
    - a request with tools and a reasoning_effort other than 'none', to a model in
      :data:`~.known_models.TOOLS_REJECT_REASONING_EFFORT_MODELS`, sets reasoning_effort to 'none'.
    - a request with a reasoning_effort that its model doesn't support, by
      :data:`~.known_models.SUPPORTED_REASONING_EFFORTS`, omits reasoning_effort.
    - a request without reasoning_effort, to a model in :data:`~.known_models.DEFAULT_TEMPERATURE_ONLY_MODELS`,
      omits temperature.
    - a request with a reasoning_effort other than 'none' omits temperature: every reasoning model
      accepts only its default temperature while it reasons.

    Applying them twice changes nothing more.

    :param completions_kwargs: The request body, the keyword arguments of ``openai.chat.completions.create()``.
    :type completions_kwargs: SmarterDictType
    :param model: The request's model.
    :type model: Optional[str]
    :returns: The same request body.
    :rtype: SmarterDictType
    """
    has_tools = bool(completions_kwargs.get(TOOLS_KEY))
    if has_tools and model in known_models.TOOLS_UNSUPPORTED_MODELS:
        for key in TOOL_KEYS:
            completions_kwargs.pop(key, None)
        has_tools = False
    if has_tools and model in known_models.TOOLS_REQUIRE_NO_REASONING_MODELS:
        completions_kwargs[REASONING_EFFORT_KEY] = REASONING_EFFORT_NONE

    reasoning_effort = completions_kwargs.get(REASONING_EFFORT_KEY)
    reasons = reasoning_effort is not None and reasoning_effort != REASONING_EFFORT_NONE
    if has_tools and reasons and model in known_models.TOOLS_REJECT_REASONING_EFFORT_MODELS:
        completions_kwargs[REASONING_EFFORT_KEY] = REASONING_EFFORT_NONE

    reasoning_effort = completions_kwargs.get(REASONING_EFFORT_KEY)
    supported = known_models.SUPPORTED_REASONING_EFFORTS.get(str(model))
    if reasoning_effort is not None and supported is not None and reasoning_effort not in supported:
        completions_kwargs.pop(REASONING_EFFORT_KEY)

    reasoning_effort = completions_kwargs.get(REASONING_EFFORT_KEY)
    if reasoning_effort is None and model in known_models.DEFAULT_TEMPERATURE_ONLY_MODELS:
        completions_kwargs.pop(TEMPERATURE_KEY, None)
    reasons = reasoning_effort is not None and reasoning_effort != REASONING_EFFORT_NONE
    if reasons:
        completions_kwargs.pop(TEMPERATURE_KEY, None)
    return completions_kwargs


__all__ = ["apply_model_quirks"]
