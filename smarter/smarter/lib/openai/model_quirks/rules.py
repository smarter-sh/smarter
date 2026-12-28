"""
Provide :func:`apply_model_quirks`, which adapts a chat completions request to its model.

It is applied to each request of the chat providers and the Guardrails' LLM judge, and to the request that the workbench
displays. The sets of models are accessed as attributes of :mod:`.known_models`, so that tests can patch them there.
"""

from typing import Optional

from smarter.lib.typing import SmarterDictType

from . import known_models
from .const import (
    REASONING_EFFORT_KEY,
    REASONING_EFFORT_NONE,
    TEMPERATURE_KEY,
    TOOL_KEYS,
    TOOLS_KEY,
)


def apply_model_quirks(completions_kwargs: SmarterDictType, model: Optional[str]) -> SmarterDictType:
    """
    Adapt a chat completions request, in place, to the parameters that its model supports.

    The following rules are applied in this order:

    - If the model is in :data:`~.known_models.TOOLS_UNSUPPORTED_MODELS`, tools, tool_choice and parallel_tool_calls are
      removed.
    - If the request has tools and the model is in :data:`~.known_models.TOOLS_REQUIRE_NO_REASONING_MODELS`,
      reasoning_effort is set to 'none'.
    - If the request has tools and a reasoning_effort other than 'none', and the model is in
      :data:`~.known_models.TOOLS_REJECT_REASONING_EFFORT_MODELS`, reasoning_effort is set to 'none'.
    - If :data:`~.known_models.SUPPORTED_REASONING_EFFORTS` shows that the model doesn't support the reasoning_effort,
      it is removed.
    - If the request has no reasoning_effort, and the model is in
      :data:`~.known_models.DEFAULT_TEMPERATURE_ONLY_MODELS`, temperature is removed.
    - If the request has a reasoning_effort other than 'none', temperature is removed.

    The function is idempotent, so it can be applied again before a request is retried.

    :param completions_kwargs: The keyword arguments of ``openai.chat.completions.create()``.
    :param model: The name of the model.
    :returns: ``completions_kwargs``.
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
