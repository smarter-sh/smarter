"""
Describe which request parameters a chat model supports.

OpenAI's models differ in the parameters that they accept. For example, reasoning models reject most temperatures, and
some models reject function tools at certain reasoning efforts. The api responds to an unsupported combination with an
error, and the user's prompt fails. :class:`OpenAIModelCapabilities` describes the rules of a model, so that Smarter can
correct a request before sending it, and reject an LLMClient manifest with settings that its model doesn't support.

:mod:`smarter.lib.openai.model_capabilities.table` contains the capabilities of each model.
"""

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict

DEFAULT_TEMPERATURE = 1.0
"""The only temperature that reasoning models support while they reason."""

REASONING_EFFORT_NONE = "none"
"""The value of reasoning_effort with which a reasoning model responds without reasoning."""

TemperatureRule = Literal[
    "any",
    "default_only",
    "default_only_unless_none",
    "default_only_with_effort",
    "rejected",
]
"""The names of the rules for the temperature.

See :attr:`OpenAIModelCapabilities.temperature`.
"""

ToolsRule = Literal["any", "no_explicit_effort", "effort_none_only", "rejected"]
"""The names of the rules for function tools.

See :attr:`OpenAIModelCapabilities.tools`.
"""


class OpenAIModelCapabilities(BaseModel):
    """
    The request parameters that a model supports in v1/chat/completions.

    The fields are in the order in which the api validates the parameters. If a request violates several rules, the api
    reports the first.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    reasoning_efforts: tuple[str, ...]
    """
    The supported values of reasoning_effort.

    Empty for a model without reasoning, which rejects the parameter.
    """

    max_tokens: bool
    """
    Whether the model supports the legacy parameter max_tokens.

    Reasoning models require max_completion_tokens instead.
    """

    temperature: TemperatureRule
    """
    The supported temperatures.

    - ``any``: any temperature.
    - ``default_only``: only :data:`DEFAULT_TEMPERATURE`.
    - ``default_only_unless_none``: any temperature with a reasoning_effort of 'none', otherwise only the default.
    - ``default_only_with_effort``: only the default with a reasoning_effort other than 'none', otherwise any
      temperature.
    - ``rejected``: the parameter is rejected.
    """

    tools: ToolsRule
    """
    The conditions under which the model supports function tools.

    - ``any``: always.
    - ``no_explicit_effort``: if reasoning_effort is omitted or 'none'.
    - ``effort_none_only``: if reasoning_effort is 'none'.
    - ``rejected``: never. The api returns 404.
    """

    @property
    def reasons(self) -> bool:
        """Whether the model is a reasoning model."""
        return bool(self.reasoning_efforts)

    @property
    def accepts_tools(self) -> bool:
        """Whether the model supports function tools at any reasoning effort."""
        if self.tools == "rejected":
            return False
        if self.tools == "effort_none_only":
            return REASONING_EFFORT_NONE in self.reasoning_efforts
        return True

    def accepts_temperature(self, temperature: float, reasoning_effort: Optional[str]) -> bool:
        """
        Return whether the model supports a temperature at a given reasoning effort.

        A request that specifies the default temperature is accepted by every model that supports the parameter at all.

        .. code-block:: python

            model = OpenAIModelCapabilities(reasoning_efforts=("low", "high"), max_tokens=False, temperature="default_only", tools="any")
            model.accepts_temperature(1.0, "low")  # True
            model.accepts_temperature(0.5, "low")  # False

        :param temperature: The temperature.
        :param reasoning_effort: The reasoning_effort of the request, or None if it is omitted.
        :returns: True if the model supports the temperature.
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
