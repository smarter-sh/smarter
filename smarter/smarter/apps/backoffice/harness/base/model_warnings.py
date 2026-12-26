"""
Warn the prompt engineer, in sandbox mode, about the LLMClient's settings that its model doesn't accept.

When a model rejects part of a request, :mod:`.completions` changes the request and sends it again, so that the
LLMClient still answers. The prompt engineer would never know that their manifest asks for something the model
ignores: a ``defaultTemperature`` that a reasoning model rejects, a ``defaultReasoningEffort`` that the model doesn't
support, or tools that it answered without. :class:`ModelWarningsMixin` compares the request that the model accepted
with the LLMClient's settings (:meth:`ModelWarningsMixin.warn_about_llmclient_settings`), and adds a Smarter message
for each difference, once per prompt.

Smarter Chat displays Smarter messages in sandbox mode only, so the prompt engineer reads these warnings in the
workbench, and the LLMClient's users never do.
"""

from typing import Optional

from smarter.apps.backoffice.prompt.content_choices import CONTENT_CHOICE_FUNCTIONS
from smarter.apps.backoffice.provider.services.text_completion.lib.internal_keys import (
    _InternalKeys,
)
from smarter.lib import logging
from smarter.lib.openai.model_capabilities import closest_reasoning_effort
from smarter.lib.openai.model_quirks import (
    REASONING_EFFORT_NONE,
    REASONING_MODEL_DEFAULT_TEMPERATURE,
    SUPPORTED_REASONING_EFFORTS,
    TEMPERATURE_REJECTED_MODELS,
    TOOLS_MODEL_SUGGESTION,
    TOOLS_WITH_REASONING_MODEL_SUGGESTION,
)
from smarter.lib.typing import SmarterDictType

from . import (
    SmarterHarnessBase,
)
from .const import (
    should_log,
)

base_logger = logging.getSmarterLogger(__name__)
logger = logging.WaffleSwitchedLoggerWrapper(base_logger, should_log)


class ModelWarningsMixin(SmarterHarnessBase):
    """
    Warn the prompt engineer, in sandbox mode, about the LLMClient's settings that its model left out or changed.

    Smarter Chat displays smarter messages in sandbox mode only, so the prompt engineer sees these
    warnings, and the LLMClient's users don't. See :meth:`warn_about_llmclient_settings`.
    """

    def llmclient_settings(self) -> tuple[Optional[float], Optional[str]]:
        """
        The temperature and reasoning effort that the prompt's LLMClient sets in its manifest, if any.

        :returns: ``(defaultTemperature, defaultReasoningEffort)``, each None when the LLMClient
            leaves it to the defaults, or when there is no LLMClient.
        :rtype: tuple[Optional[float], Optional[str]]
        """
        prompt = getattr(self, "prompt", None)
        llmclient = getattr(prompt, "llmclient", None)
        temperature = getattr(llmclient, "default_temperature", None)
        if not isinstance(temperature, (int, float)):
            temperature = None
        reasoning_effort = getattr(llmclient, "default_reasoning_effort", None)
        if not isinstance(reasoning_effort, str):
            reasoning_effort = None
        if not reasoning_effort:
            reasoning_effort = None
        return temperature, reasoning_effort

    def warn_about_llmclient_settings(self, sent_kwargs: SmarterDictType) -> None:
        """
        Warn, in sandbox mode, about the LLMClient's settings that an accepted request left out or changed.

        :param sent_kwargs: The request that the model accepted.
        :returns: None
        :rtype: None
        """
        temperature, reasoning_effort = self.llmclient_settings()
        sent_effort = sent_kwargs.get(_InternalKeys.REASONING_EFFORT_KEY)
        sent_temperature = _InternalKeys.TEMPERATURE_KEY in sent_kwargs
        if temperature is not None and not sent_temperature:
            if self.temperature_was_used(temperature):
                logger.debug(
                    "model %s ran at its default temperature %s, the LLMClient's",
                    self.model,
                    temperature,
                )
            else:
                self.append_message_temperature_unsupported(temperature, sent_effort)
        if reasoning_effort is None:
            return
        if sent_effort == reasoning_effort:
            return
        has_tools = bool(sent_kwargs.get(_InternalKeys.TOOLS_KEY))
        if sent_effort == REASONING_EFFORT_NONE and has_tools:
            self.append_message_reasoning_effort_for_tools(reasoning_effort)
            return
        self.append_message_reasoning_effort_unsupported(reasoning_effort)

    def temperature_was_used(self, temperature: float) -> bool:
        """
        Whether a request without temperature still ran at the LLMClient's defaultTemperature.

        A model that accepts only its default temperature runs at that default when the request omits
        temperature. If the LLMClient asked for the default, nothing was ignored. A model that rejects
        every temperature, e.g. a search model, didn't use it.

        :param temperature: The LLMClient's temperature.
        :returns: True if the model's default temperature is the LLMClient's.
        :rtype: bool
        """
        if str(self.model) in TEMPERATURE_REJECTED_MODELS:
            return False
        is_default = temperature == REASONING_MODEL_DEFAULT_TEMPERATURE
        return is_default

    def append_message_tools_unsupported(self, offered_tools: list[SmarterDictType]) -> None:
        """
        Append a smarter message that says the model answered without the tools that it can't use.

        The tools with which the LLM asks questions are Smarter's own, so there is nothing to warn about: the LLM asks
        in plain text.

        :param offered_tools: The tools that the request left out.
        :returns: None
        :rtype: None
        """
        tool_names = []
        for tool in offered_tools:
            function = tool.get("function") or {}
            name = function.get("name")
            if name and name not in CONTENT_CHOICE_FUNCTIONS:
                tool_names.append(str(name))
        if not tool_names:
            return
        names = ", ".join(tool_names)
        content = (
            f"Warning: model {self.model} can't use function tools in /v1/chat/completions, so it answered "
            f"without these tools: {names}. To use them, set spec.config.prompt.defaultModel to a model "
            f"that can, e.g. defaultModel: {TOOLS_MODEL_SUGGESTION}. Otherwise remove the tools from "
            "spec.plugins, spec.mcpClients and spec.extensions, so that the LLMClient doesn't offer them."
        )
        self.append_model_warning(content)

    def append_message_temperature_unsupported(self, temperature: float, sent_effort: Optional[str]) -> None:
        """
        Append a smarter message that says the model ignored the LLMClient's defaultTemperature, which it doesn't.

        accept.

        :param temperature: The LLMClient's temperature.
        :param sent_effort: The reasoning_effort of the accepted request, if any.
        :returns: None
        :rtype: None
        """
        if sent_effort is not None and sent_effort != REASONING_EFFORT_NONE:
            content = (
                f"Warning: model {self.model} accepts only its default temperature while it reasons, so it "
                f"ignored spec.config.prompt.defaultTemperature: {temperature} at reasoning effort {sent_effort}. "
                f"To use this temperature, set defaultReasoningEffort: {REASONING_EFFORT_NONE}, if the model "
                "supports it. Otherwise remove defaultTemperature."
            )
            self.append_model_warning(content)
            return
        supported = SUPPORTED_REASONING_EFFORTS.get(str(self.model)) or ()
        content = (
            f"Warning: model {self.model} doesn't accept spec.config.prompt.defaultTemperature: {temperature}, "
            f"so it used its default temperature. Remove defaultTemperature, or set it to the default of "
            f"reasoning models, defaultTemperature: {REASONING_MODEL_DEFAULT_TEMPERATURE}."
        )
        if REASONING_EFFORT_NONE in supported:
            content = (
                content + f" This model accepts other temperatures without reasoning: to use {temperature}, set "
                f"defaultReasoningEffort: {REASONING_EFFORT_NONE}."
            )
        self.append_model_warning(content)

    def append_message_reasoning_effort_unsupported(self, reasoning_effort: str) -> None:
        """
        Append a smarter message that says the model doesn't support the LLMClient's defaultReasoningEffort.

        :param reasoning_effort: The LLMClient's reasoning effort.
        :returns: None
        :rtype: None
        """
        supported = SUPPORTED_REASONING_EFFORTS.get(str(self.model))
        if not supported:
            content = (
                f"Warning: model {self.model} doesn't reason, so it ignored "
                f"spec.config.prompt.defaultReasoningEffort: {reasoning_effort}. Remove defaultReasoningEffort, "
                f"or choose a reasoning model, e.g. defaultModel: {TOOLS_WITH_REASONING_MODEL_SUGGESTION}."
            )
            self.append_model_warning(content)
            return
        suggestion = closest_reasoning_effort(reasoning_effort, supported)
        listed = ", ".join(supported)
        content = (
            f"Warning: model {self.model} doesn't support spec.config.prompt.defaultReasoningEffort: "
            f"{reasoning_effort}, so it reasoned at its default effort. It supports {listed}: e.g. set "
            f"defaultReasoningEffort: {suggestion}."
        )
        self.append_model_warning(content)

    def append_message_reasoning_effort_for_tools(self, reasoning_effort: str) -> None:
        """
        Append a smarter message that says the requests that offer tools reasoned at 'none', not at the LLMClient's.

        effort.

        :param reasoning_effort: The LLMClient's reasoning effort.
        :returns: None
        :rtype: None
        """
        content = (
            f"Warning: model {self.model} uses function tools only at reasoning effort {REASONING_EFFORT_NONE}, "
            f"so the requests that offer the LLMClient's tools reasoned at {REASONING_EFFORT_NONE}, not at "
            f"spec.config.prompt.defaultReasoningEffort: {reasoning_effort}. Answers without tools reason at "
            f"{reasoning_effort}. To reason at {reasoning_effort} with tools, choose a model that allows it, "
            f"e.g. defaultModel: {TOOLS_WITH_REASONING_MODEL_SUGGESTION}."
        )
        self.append_model_warning(content)

    def append_model_warning(self, content: str) -> None:
        """
        Append a smarter message that warns that the LLMClient's settings don't suit its model, once per prompt.

        Smarter Chat displays smarter messages in sandbox mode only, so the prompt engineer sees the
        warning and the LLMClient's users don't. A prompt's later requests, e.g. after tool calls,
        don't repeat it.

        :param content: The warning.
        :returns: None
        :rtype: None
        """
        warnings = getattr(self, "model_warnings", None)
        if warnings is None:
            warnings = set()
            self.model_warnings = warnings
        if content in warnings:
            return
        warnings.add(content)
        base_logger.warning(
            "%s",
            content,
        )
        self.append_note(content)
