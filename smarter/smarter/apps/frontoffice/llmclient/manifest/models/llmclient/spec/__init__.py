"""Smarter API Manifest - LLMClient.spec."""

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


OPENAI_PROVIDER = "openai"


class SAMLLMClientSpec(AbstractSAMOwnedSpecBase):
    """Smarter API LLMClient Manifest LLMClient.spec."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    config: SAMLLMClientSpecConfig = Field(
        ..., description=f"{class_identifier}.config[object]. The configuration for the {MANIFEST_KIND}."
    )
    plugins: Optional[List[str]] = Field(
        None,
        description=f"{class_identifier}.plugins[list]. Optional. The names of existing plugins (Plugin, ApiPlugin, "
        f"SqlPlugin, WebsearchPlugin, ImageSearchPlugin, SkillPlugin) whose tools the {MANIFEST_KIND} offers the LLM. "
        "Example: ['image_search']. Each must be a plugin that you own, or that is shared with you. Plugins are a proprietary extensibility model for tool calling and are not the same as OpenAI plugins. See https://docs.smarter.sh/smarter-resources/smarter-llmtool.html for more information.",
    )
    extensions: Optional[List[str]] = Field(
        None,
        description=f"{class_identifier}.extensions[list]. Optional. The slugs of the Extensions whose tools the {MANIFEST_KIND} offers the LLM. Example: ['weather', 'calculator']. Extensions are Python packages that a platform administrator installs; each must be installed, enabled and available to your account. See https://docs.smarter.sh/ for more information.",
    )
    guardrails: Optional[List[str]] = Field(
        None,
        description=(
            f"{class_identifier}.guardrails[list]. Optional. The names of the Guardrails that protect the "
            f"{MANIFEST_KIND}'s prompts. Example: ['pii_redaction_input', 'prompt_injection_keyword_input']. Each "
            "must be a Guardrail that you own, or that is shared with you, such as Smarter's built-in guardrails. "
            "Input guardrails run on the user's message before it is sent to the LLM, and output guardrails on the "
            "LLM's reply before it is returned to the user, in order of their priority. Experimental."
        ),
    )
    mcpClients: Optional[List[str]] = Field(
        None,
        description=f"{class_identifier}.mcpClients[list]. Optional. The names of the MCPClients whose MCP servers' tools the {MANIFEST_KIND} offers the LLM. Example: ['deepwiki']. Each must be an MCPClient that you own, or that is shared with you. Experimental.",
    )
    vectorsearches: Optional[List[str]] = Field(
        None,
        description=(
            f"{class_identifier}.vectorsearches[list]. Optional. The names of the Vectorsearches that the "
            f"{MANIFEST_KIND} offers the LLM, each as a tool that searches the documents of its Vectorstore. "
            "Example: ['stackademy_handbook']. Each must be a Vectorsearch that you own, or that is shared with you. "
            "The LLM calls one with a search query of its own, and answers from the passages that it returns."
        ),
    )
    apiKey: Optional[str] = Field(
        None,
        description=f"{class_identifier}.apiKey[str]. Optional. The name of the API key that this llmclient uses for authentication. Example: 'my_api_key'. API keys are only necessary for llmclients that are not public facing. This is the name of the API key that is used to authenticate the llmclient with the Smarter API. API keys are issued by an administrator of the Smarter installation and are used to authenticate the llmclient with the Smarter API.",
    )

    @model_validator(mode="after")
    def validate_model_capabilities(self) -> "SAMLLMClientSpec":
        """
        Reject settings that the llmclient's OpenAI model can never honor, with the settings to use instead.

        For example: a defaultReasoningEffort that the model doesn't support, tools (plugins,
        mcpClients, extensions or vectorsearches) on a model that can't use them, or a defaultTemperature that the
        model always ignores. The models' rules are those of
        :data:`~smarter.lib.openai.model_capabilities.OPENAI_MODEL_CAPABILITIES`: other providers'
        models, and models that are not there, are not checked. Settings that only some requests
        can use are allowed, and warned about in Smarter Chat's sandbox mode.

        Only a manifest that a client sent is checked, inside
        :func:`~smarter.apps.core.manifest.models.client_manifest_validation`, e.g. by apply. A manifest
        that describe builds from an LLMClient in the database is not, so that one that was applied
        before the check, or before its model's rules changed, can still be described, and fixed.

        :raises ValueError: With every error, if there are any.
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
        Check each variant of ``spec.config.experiment`` against its model, as the control's settings are.

        A variant's settings are the control's, with the variant's changes. A variant that changes the provider, and
        not the model, uses its provider's default model. A variant of a provider other than openai is not checked,
        as the control isn't.

        :param has_tools: Whether the LLMClient has tools, which every variant has too.
        :raises ValueError: With the first variant's errors, if one has any.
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
