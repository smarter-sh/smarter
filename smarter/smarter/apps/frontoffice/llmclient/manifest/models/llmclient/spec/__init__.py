"""
The ``spec`` section of an LLMClient manifest: its settings, and the names of the resources that it uses.

The settings are in :mod:`~smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config`. When a client
sends a manifest, this module also verifies that the settings suit the model that the manifest names.
"""

from typing import ClassVar, List, Optional

from pydantic import Field, model_validator

from smarter.apps.core.manifest.models import (
    AbstractSAMOwnedSpecBase,
    is_client_manifest,
)
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.const import (
    MANIFEST_KIND,
)
from smarter.lib.openai.model_capabilities import llmclient_settings_errors

from .config import SAMLLMClientSpecConfig

MODULE_IDENTIFIER = f"{MANIFEST_KIND}.spec"
"""The name of this section in the models' error messages."""


OPENAI_PROVIDER = "openai"
"""The Provider whose models' capabilities are verified, which is also assumed for a manifest that names none."""


class SAMLLMClientSpec(AbstractSAMOwnedSpecBase):
    """The ``spec`` of an LLMClient manifest: its settings, and the tools and guardrails that it uses."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    config: SAMLLMClientSpecConfig = Field(
        ..., description="The LLMClient's prompt, look, authentication and optional features."
    )
    plugins: Optional[List[str]] = Field(
        None,
        description="The names of existing plugins (Plugin, ApiPlugin, "
        f"SqlPlugin, WebsearchPlugin, ImageSearchPlugin, SkillPlugin) whose tools the {MANIFEST_KIND} offers the LLM. "
        "Example: ['image_search']. Each must be a plugin that you own, or that is shared with you. Plugins are a proprietary extensibility model for tool calling and are not the same as OpenAI plugins. See https://docs.smarter.sh/smarter-resources/smarter-llmtool.html for more information.",
    )
    extensions: Optional[List[str]] = Field(
        None,
        description=f"The slugs of the Extensions whose tools the {MANIFEST_KIND} offers the LLM. Example: ['weather', 'calculator']. Extensions are Python packages that a platform administrator installs; each must be installed, enabled and available to your account. See https://docs.smarter.sh/ for more information.",
    )
    guardrails: Optional[List[str]] = Field(
        None,
        description=(
            "The names of the Guardrails that protect the "
            f"{MANIFEST_KIND}'s prompts. Example: ['pii_redaction_input', 'prompt_injection_keyword_input']. Each "
            "must be a Guardrail that you own, or that is shared with you, such as Smarter's built-in guardrails. "
            "Input guardrails run on the user's message before it is sent to the LLM, and output guardrails on the "
            "LLM's reply before it is returned to the user, in order of their priority. Experimental."
        ),
    )
    mcpClients: Optional[List[str]] = Field(
        None,
        description=f"The names of the MCPClients whose MCP servers' tools the {MANIFEST_KIND} offers the LLM. Example: ['deepwiki']. Each must be an MCPClient that you own, or that is shared with you. Experimental.",
    )
    vectorsearches: Optional[List[str]] = Field(
        None,
        description=(
            "The names of the Vectorsearches that the "
            f"{MANIFEST_KIND} offers the LLM, each as a tool that searches the documents of its Vectorstore. "
            "Example: ['stackademy_handbook']. Each must be a Vectorsearch that you own, or that is shared with you. "
            "The LLM calls one with a search query of its own, and answers from the passages that it returns."
        ),
    )
    apiKey: Optional[str] = Field(
        None,
        description="The name of the API key that this llmclient uses for authentication. Example: 'my_api_key'. API keys are only necessary for llmclients that are not public facing. This is the name of the API key that is used to authenticate the llmclient with the Smarter API. API keys are issued by an administrator of the Smarter installation and are used to authenticate the llmclient with the Smarter API.",
    )

    @model_validator(mode="after")
    def validate_model_capabilities(self) -> "SAMLLMClientSpec":
        """
        Reject settings that the LLMClient's OpenAI model can never honor, and suggest the settings to use instead.

        Examples are a ``defaultReasoningEffort`` that the model doesn't support, tools on a model that can't use them,
        and a ``defaultTemperature`` that the model always ignores. The rules are those of
        :data:`~smarter.lib.openai.model_capabilities.OPENAI_MODEL_CAPABILITIES`. Models that it doesn't contain, and
        those of other providers, are not verified. Settings that only some requests can use are permitted, and Smarter
        Chat warns about them in sandbox mode.

        Only a manifest that a client sent is verified
        (:func:`~smarter.apps.core.manifest.models.client_manifest_validation`). An LLMClient that was applied before a
        rule changed can therefore still be described, and corrected.

        :returns: The spec, unchanged.
        :raises ValueError: If any setting doesn't suit the model. The message lists every error.
        """
        if not is_client_manifest():
            return self
        prompt = self.config.prompt
        has_tools = bool(self.plugins) or bool(self.mcpClients) or bool(self.extensions) or bool(self.vectorsearches)
        self.check_experiment_settings(has_tools)
        provider = prompt.provider or OPENAI_PROVIDER
        if provider != OPENAI_PROVIDER:
            return self
        errors = llmclient_settings_errors(
            model=prompt.defaultModel,
            temperature=prompt.defaultTemperature,
            reasoning_effort=prompt.defaultReasoningEffort,
            has_tools=has_tools,
        )
        if errors:
            listed = " ".join(errors)
            raise ValueError(f"spec.config.prompt doesn't suit its model. {listed}")
        return self

    def check_experiment_settings(self, has_tools: bool) -> None:
        """
        Verify that the settings of each variant of ``spec.config.experiment`` suit its model.

        The settings of a variant are those of the control, with the variant's changes. A variant that changes the
        provider, but not the model, uses the default model of its provider. A variant of a provider other than OpenAI
        is not verified.

        :param has_tools: Whether the LLMClient has tools, which every variant then has too.
        :raises ValueError: If the settings of a variant don't suit its model. The message lists the errors of the first
            such variant.
        """
        experiment = self.config.experiment
        if experiment is None:
            return
        prompt = self.config.prompt
        for variant in experiment.variants:
            changes = variant.prompt
            control_provider = prompt.provider or OPENAI_PROVIDER
            provider = changes.provider or control_provider
            if provider != OPENAI_PROVIDER:
                continue
            model = changes.defaultModel
            if model is None and provider == control_provider:
                model = prompt.defaultModel
            temperature = prompt.defaultTemperature
            if changes.defaultTemperature is not None:
                temperature = changes.defaultTemperature
            errors = llmclient_settings_errors(
                model=model,
                temperature=temperature,
                reasoning_effort=prompt.defaultReasoningEffort,
                has_tools=has_tools,
            )
            if errors:
                listed = " ".join(errors)
                raise ValueError(f"spec.config.experiment variant '{variant.name}' doesn't suit its model. {listed}")
