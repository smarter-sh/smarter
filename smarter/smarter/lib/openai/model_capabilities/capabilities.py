"""
The rules of what one OpenAI chat model accepts, as a frozen Pydantic model.

OpenAI's chat models disagree about request parameters that look harmless, and the disagreements follow a handful
of patterns. :class:`OpenAIModelCapabilities` names each pattern once, as a field whose value is one of a few rules,
so that a model's whole behavior is four values that a reader can compare at a glance:

- ``reasoning_efforts``: the values of reasoning_effort that it accepts, or none for a model that doesn't reason;
- ``max_tokens``: whether it accepts the legacy max_tokens, or wants max_completion_tokens;
- ``temperature``: a :data:`TemperatureRule`, e.g. ``default_only_unless_none``, a model that accepts only
  :data:`DEFAULT_TEMPERATURE`, unless reasoning_effort is 'none';
- ``tools``: a :data:`ToolsRule`, e.g. ``effort_none_only``, a model that accepts function tools only with
  reasoning_effort 'none'.

The model's methods answer the questions that callers ask of these rules: whether it reasons
(:attr:`~OpenAIModelCapabilities.reasons`), whether it can use tools at all, which takes both the tools rule and
the supported efforts into account (:attr:`~OpenAIModelCapabilities.accepts_tools`), and whether it accepts a
temperature at a given reasoning effort (:meth:`~OpenAIModelCapabilities.accepts_temperature`). The rules are
checked in the order of the fields, the order in which the vendor checks them, so a request that breaks two rules
gets the error of the first.

Every model's rules are in :mod:`.table`. This module holds only the vocabulary, so that the table, the
LLMClient's settings checks (:mod:`.settings_errors`) and :mod:`smarter.lib.openai.model_quirks` share one
definition of each rule.
"""

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict

DEFAULT_TEMPERATURE = 1.0
"""The only temperature that a reasoning model accepts while it reasons."""

REASONING_EFFORT_NONE = "none"

TemperatureRule = Literal[
    "any",
    "default_only",
    "default_only_unless_none",
    "default_only_with_effort",
    "rejected",
]
ToolsRule = Literal["any", "no_explicit_effort", "effort_none_only", "rejected"]


class OpenAIModelCapabilities(BaseModel):
    """
    The request parameters that one model accepts in v1/chat/completions.

    The vendor checks them in the order of the fields: a request that breaks two rules gets the
    error of the first.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    reasoning_efforts: tuple[str, ...]
    """The reasoning_effort values that the model accepts.

    Empty if it doesn't reason, and rejects the parameter.
    """

    max_tokens: bool
    """Whether the model accepts the legacy max_tokens.

    Reasoning models want max_completion_tokens.
    """

    temperature: TemperatureRule
    """
    Which temperatures the model accepts:

    - ``any``: any.
    - ``default_only``: only :data:`DEFAULT_TEMPERATURE`.
    - ``default_only_unless_none``: only the default, unless reasoning_effort is 'none'.
    - ``default_only_with_effort``: any without reasoning_effort, or with 'none'; only the default with another effort.
    - ``rejected``: none, not even the default.
    """

    tools: ToolsRule
    """
    When the model accepts function tools:

    - ``any``: always.
    - ``no_explicit_effort``: without reasoning_effort, or with 'none'.
    - ``effort_none_only``: only with reasoning_effort 'none'.
    - ``rejected``: never, with a 404.
    """

    @property
    def reasons(self) -> bool:
        """Whether the model is a reasoning model: it accepts reasoning_effort."""
        return bool(self.reasoning_efforts)

    @property
    def accepts_tools(self) -> bool:
        """Whether the model can use function tools in v1/chat/completions at all."""
        if self.tools == "rejected":
            return False
        if self.tools == "effort_none_only":
            return REASONING_EFFORT_NONE in self.reasoning_efforts
        return True

    def accepts_temperature(self, temperature: float, reasoning_effort: Optional[str]) -> bool:
        """
        Whether the model accepts a temperature at a reasoning effort.

        :param temperature: The temperature.
        :param reasoning_effort: The request's reasoning_effort, or None for the model's default.
        :returns: True if the model accepts it.
        """
        if self.temperature == "rejected":
            return False
        if temperature == DEFAULT_TEMPERATURE:
            return True
        if self.temperature == "any":
            return True
        if self.temperature == "default_only_unless_none":
            return reasoning_effort == REASONING_EFFORT_NONE
        if self.temperature == "default_only_with_effort":
            return reasoning_effort in (None, REASONING_EFFORT_NONE)
        return False


__all__ = [
    "DEFAULT_TEMPERATURE",
    "REASONING_EFFORT_NONE",
    "OpenAIModelCapabilities",
    "TemperatureRule",
    "ToolsRule",
]
