"""Smarter API Manifest - Plugin.spec."""

import os
import re
from typing import ClassVar, List, Optional

from pydantic import Field, field_validator, model_validator

from smarter.common.conf import smarter_settings
from smarter.lib.manifest.models import (
    AbstractSAMOwnedSpecBase,
    AbstractSAMSpecBase,
    is_client_manifest,
)
from smarter.lib.manifest.system_role import (
    SMARTER_MAX_SYSTEM_ROLE_LENGTH,
    warn_if_long_system_role,
)
from smarter.lib.openai.enum import OpenAIReasoningEffort
from smarter.lib.openai.model_capabilities import llmclient_settings_errors

from .actions import (
    SAMLLMClientSpecConfigActions,
)
from .agents import (
    SAMLLMClientSpecConfigAgents,
)
from .approval import (
    SAMLLMClientSpecConfigApproval,
)
from .authentication import (
    SAMLLMClientSpecConfigAuthentication,
)
from .const import (
    MANIFEST_KIND,
)
from .experiment import (
    SAMLLMClientSpecConfigExperiment,
)
from .feedback import (
    SAMLLMClientSpecConfigFeedback,
)
from .memory import (
    SAMLLMClientSpecConfigMemory,
)
from .profile import (
    SAMLLMClientSpecConfigProfile,
)
from .styles import (
    SAMLLMClientSpecConfigStyles,
)

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"
ORIGIN_PATTERN = re.compile(r"^https?://[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)*(:\d{1,5})?$")
"""An origin, as browsers send it in the ``Origin`` header: a scheme, a host and an optional port."""


class SAMLLMClientCustomDomain(AbstractSAMSpecBase):
    """Smarter API LLMClient Manifest LLMClient.spec.config.customDomain."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".configuration.customDomain"

    aws_hosted_zone_id: str = Field(
        ...,
        description=(
            f"{class_identifier}.aws_hosted_zone_id[str]. Required. The AWS hosted zone ID for this domain name. Example: Z08678681MEAGNEVHT5I8"
        ),
    )
    domain_name: str = Field(
        ...,
        description=(f"{class_identifier}.domain_name[str]. Required. The domain name. Example: example.com"),
    )


class SAMLLMClientSpecConfigPrompt(AbstractSAMSpecBase):
    """
    Smarter API LLMClient Manifest LLMClient.spec.config.prompt.

    What the LLMClient is and does: its LLM provider, model and system prompt, the text of its chat
    (its name, welcome message, example prompts and placeholder), and where it is published.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".configuration.prompt"

    subdomain: Optional[str] = Field(
        None,
        description=(
            f"{class_identifier}.subdomain[str]. Optional. The subdomain to use for the llmclient for published public urls. Example: https://<subdomain>.3141-5926-5359.api.example.com"
        ),
    )
    customDomain: Optional[SAMLLMClientCustomDomain] = Field(
        None,
        description=(
            f"{class_identifier}.custom_domain[str]. Optional. The custom domain to use for the llmclient. Example: example.com"
        ),
    )
    deployed: Optional[bool] = Field(
        default=None,
        description=(
            f"{class_identifier}.deployed[bool]. Optional. Whether the llmclient is deployed. Deployed means that "
            "the llmclient is available for use outside the Smarter Prompt Engineer Workbench, at its own url. "
            "true deploys it and false undeploys it, as smarter deploy and smarter undeploy do. Leave it out to "
            "keep the llmclient's deployed state as it is, e.g. when a deployed llmclient's manifest is applied again."
        ),
    )
    provider: Optional[str] = Field(
        None,
        description=f"{class_identifier}.provider[str]. Optional. The provider to use for the llmclient.",
    )
    defaultModel: Optional[str] = Field(
        None,
        description=f"{class_identifier}.default_model[str]. Optional. The default model to use for the llmclient. This changes routinely and is currently defaults to {smarter_settings.llm_default_model}",
    )
    defaultSystemRole: Optional[str] = Field(
        None,
        max_length=SMARTER_MAX_SYSTEM_ROLE_LENGTH,
        description=f"{class_identifier}.default_system_role[str]. Optional. The default system prompt to use for the llmclient. This defaults to the following value:\n{smarter_settings.llm_default_system_role}.\nThe system prompt is the first message in the conversation and is used to set the context for the llmclient. It is sent with every prompt, so its tokens count towards every turn's cost. The maximum length of the system prompt is {SMARTER_MAX_SYSTEM_ROLE_LENGTH} characters.",
    )
    defaultTemperature: Optional[float] = Field(
        None,
        ge=0.0,
        le=1.0,
        description=f"{class_identifier}.default_temperature[float]. Optional. The default temperature to use for the llmclient. This defaults to {smarter_settings.llm_default_temperature}.\nThe temperature is a floating point value between 0 and 1 that controls the randomness of the llmclient's responses. A value of 0 means that the llmclient will always choose the most likely response, while a value of 1 means that the llmclient will choose a random response. Low values work better for information retrieval tasks, while high values work better for creative tasks.",
    )
    defaultReasoningEffort: Optional[OpenAIReasoningEffort] = Field(
        default=None,
        description=(
            f"{class_identifier}.default_reasoning_effort[str]. Optional. How much a reasoning model reasons before "
            "it answers: none, minimal, low, medium, high or xhigh. When it is not set, the model reasons at its own "
            "default effort. Each model supports some of these values, and models that don't reason, e.g. gpt-4o, "
            "support none of them: an effort that the model doesn't support is left out, with a warning in the "
            "chat's sandbox mode. Some models use function tools only with none, e.g. gpt-6-luna, so the requests "
            "that offer the llmclient's tools use none, and the final answer uses this effort. A reasoning model "
            "ignores defaultTemperature at any effort but none. Example: high."
        ),
    )
    defaultMaxTokens: Optional[int] = Field(
        None,
        gt=0,
        description=f"{class_identifier}.default_max_tokens[int]. Optional. The default max tokens to use for the llmclient. This defaults to {smarter_settings.llm_default_max_tokens}.\nThe max tokens is an integer value that controls the maximum number of tokens in the llmclient's response. The maximum number of tokens is the sum of the tokens in the prompt and the tokens in the response. The maximum number of tokens varies by provider. Refer to vendor documentation as this value routinely changes as new models are released.",
    )

    appName: Optional[str] = Field(
        None,
        description=f"{class_identifier}.app_name[str]. Optional. The name of the llmclient. Example: 'Sales Support LLMClient'. This is the name that will be displayed to users in the Smarter Prompt Engineer Workbench, as well as any production UI that leverages the SmarterChat React.js Component - https://www.npmjs.com/package/@smarter.sh/ui-prompt.",
    )
    appAssistant: Optional[str] = Field(
        None,
        description=f"{class_identifier}.app_assistant[str]. Optional. The assistant name of the llmclient. Example: 'Joe'. This is the fictitious assistant name that will be displayed to users in the Smarter Prompt Engineer Workbench, as well as any production UI that leverages the SmarterChat React.js Component - https://www.npmjs.com/package/@smarter.sh/ui-prompt.",
    )
    appWelcomeMessage: Optional[str] = Field(
        None,
        description=f"{class_identifier}.app_welcome_message[str]. Optional. The welcome message of the llmclient. Example: 'Welcome to Smarter's sales support llmclient!' The welcome messages will appear as the first assistant message in each message list from the Smarter Prompt Engineer Workbench, as well as any production UI that leverages the SmarterChat React.js Component - https://www.npmjs.com/package/@smarter.sh/ui-prompt.",
    )
    appExamplePrompts: Optional[List[str]] = Field(
        None,
        description=f"{class_identifier}.app_example_prompts[list]. Optional. A list of example prompts to add to new prompt sessions. These are intended to be brief, and the list is assumed to include only a few examples. Example: ['How do I get a refund?', 'What is the return policy?']. These are intended to help the user to understand the llmclient's capabilities. These will be displayed to users in the Smarter Prompt Engineer Workbench, as well as any production UI that leverages the SmarterChat React.js Component - https://www.npmjs.com/package/@smarter.sh/ui-prompt.",
    )
    appPlaceholder: Optional[str] = Field(
        None,
        description=f"{class_identifier}.app_placeholder[str]. Optional. The text placeholder added to the prompt input box for all new prompt sessions. Example: 'ask me anything...'. The place holder will be displayed to users in the Smarter Prompt Engineer Workbench, as well as any production UI that leverages the SmarterChat React.js Component - https://www.npmjs.com/package/@smarter.sh/ui-prompt.",
    )
    appInfoUrl: Optional[str] = Field(
        None,
        description=f"{class_identifier}.app_info_url[str]. Optional. The custom info URL of the llmclient. This is a user control button located on the right-hand side of the header of the Smarter Prompt Engineer Workbench, as well as any production UI that leverages the SmarterChat React.js Component - https://www.npmjs.com/package/@smarter.sh/ui-prompt.",
    )
    appFileAttachment: Optional[bool] = Field(
        False,
        description=f"{class_identifier}.app_file_attachment[bool]. Optional. Whether the llmclient supports file attachments. Defaults to False. When set to True, a file attachment button will be displayed in the prompt input box of the Smarter Prompt Engineer Workbench, as well as any production UI that leverages the SmarterChat React.js Component - https://www.npmjs.com/package/@smarter.sh/ui-prompt.",
    )
    allowedOrigins: Optional[List[str]] = Field(
        default_factory=list,
        description=(
            f"{class_identifier}.allowed_origins[list[str]]. Optional. The origins of the web pages that may call "
            "this llmclient from a browser, with the @smarter.sh/ui-chat React component, in addition to those that "
            "the Smarter installation allows. An origin is a scheme, a host and an optional port, without a path or a "
            "wildcard. Example: ['https://www.example.com', 'http://localhost:5173']."
        ),
    )
    staffOnly: bool = Field(
        default=False,
        description=(
            f"{class_identifier}.staff_only[bool]. Optional. Whether only the platform's own staff may see and use "
            "the llmclient: the staff users of the Smarter account that runs the platform, not the admins of other "
            "accounts. Defaults to False. A staff-only llmclient is in no other user's lists, workbench or apis, "
            "including at its deployed url, and only the platform's staff may apply one. Use it for an llmclient "
            "whose tools read what only staff may see, e.g. one with the smarter_operations MCPClient, of the "
            "MCPServer's staff-only tools."
        ),
    )

    @field_validator("defaultSystemRole")
    @classmethod
    def validate_default_system_role(cls, value: Optional[str]) -> Optional[str]:
        """
        Log a warning for a ``defaultSystemRole`` that is unusually long.

        :param value: The system role.
        :type value: Optional[str]
        :returns: The system role, unchanged.
        :rtype: Optional[str]
        """
        if value is None:
            return value
        return warn_if_long_system_role(value, f"{cls.class_identifier}.defaultSystemRole")

    @field_validator("allowedOrigins")
    @classmethod
    def validate_allowed_origins(cls, value: Optional[List[str]]) -> List[str]:
        """
        Validate and normalize ``allowedOrigins``: each is ``http(s)://host[:port]``, lowercased.

        :param value: The origins.
        :type value: Optional[List[str]]
        :returns: The normalized origins, without duplicates, in their order.
        :rtype: List[str]
        :raises ValueError: If an origin has a path, a wildcard, or another scheme.
        """
        origins: List[str] = []
        for origin in value or []:
            normalized = str(origin).strip().lower().rstrip("/")
            if not ORIGIN_PATTERN.match(normalized):
                raise ValueError(
                    f"allowedOrigins: {origin!r} is not an origin. Use a scheme, a host and an optional port, "
                    "e.g. 'https://www.example.com', without a path or a wildcard."
                )
            if normalized not in origins:
                origins.append(normalized)
        return origins


class SAMLLMClientSpecConfig(AbstractSAMSpecBase):
    """
    Smarter API LLMClient Manifest LLMClient.spec.config.

    ``prompt``, which is required, configures the LLMClient. The rest is optional: ``styles`` is the look of its chat,
    ``authentication`` how it recognizes the users of the application that embeds it, and ``feedback`` how people say
    whether they like its answers, ``interview`` the survey or quiz that starts each chat, ``experiment`` an A/B
    test of its prompt settings, and ``profile`` the profiles of its visitors' tastes, learned from their likes.

    Manifests written before the split have their settings directly in ``spec.config``. Apply
    rejects them, with an error that says where each setting belongs now. See
    :meth:`smarter.apps.frontoffice.llmclient.manifest.brokers.llmclient.SAMLLMClientBroker.raise_for_unknown_keys`.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".configuration"

    prompt: SAMLLMClientSpecConfigPrompt = Field(
        ...,
        description=(
            f"{class_identifier}.prompt[object]. Required. The LLMClient's LLM provider, model and system prompt, "
            "the text of its chat, and where it is published."
        ),
    )
    styles: Optional[SAMLLMClientSpecConfigStyles] = Field(
        None,
        description=(
            f"{class_identifier}.styles[object]. Optional. The look of the LLMClient's chat, in the Smarter "
            "workbench and on every page that embeds it: its logo, background image, fonts and colors. See "
            "https://docs.smarter.sh/smarter-resources/llmclient/styles.html"
        ),
    )
    authentication: Optional[SAMLLMClientSpecConfigAuthentication] = Field(
        default=None,
        description=(
            f"{class_identifier}.authentication[object]. Optional. How the deployed LLMClient recognizes the users of "
            "the application that embeds its chat, so that each has chat sessions of their own. Without it, every "
            "chat session is anonymous."
        ),
    )
    feedback: Optional[SAMLLMClientSpecConfigFeedback] = Field(
        default=None,
        description=(
            f"{class_identifier}.feedback[object]. Optional. How the people who chat with the LLMClient say whether "
            "they like an answer. Without it, the chat doesn't ask."
        ),
    )
    interview: Optional[str] = Field(
        default=None,
        description=(
            f"{class_identifier}.interview[str]. Optional. The name of an Interview, a survey or a quiz, that the chat "
            "holds with each person before it chats freely. Smarter asks its steps, and the LLM chats once it is over."
        ),
    )
    experiment: Optional[SAMLLMClientSpecConfigExperiment] = Field(
        default=None,
        description=(
            f"{class_identifier}.experiment[object]. Optional. An A/B test of the LLMClient: its prompt settings, the "
            "control, against variants that change some of them, side by side or split between chat sessions. "
            "Smarter reports which people liked better, and never applies the winner itself."
        ),
    )
    profile: Optional[SAMLLMClientSpecConfigProfile] = Field(
        default=None,
        description=(
            f"{class_identifier}.profile[object]. Optional. A profile of each visitor's tastes, learned from their "
            "likes and dislikes, that the LLMClient uses to choose what it shows them next. Only visitors whose page "
            "says that they agreed to it are profiled. Without it, Smarter keeps no profiles."
        ),
    )
    memory: Optional[SAMLLMClientSpecConfigMemory] = Field(
        default=None,
        description=(
            f"{class_identifier}.memory[object]. Optional. Facts that a visitor tells the LLMClient, which it "
            "remembers in their later chat sessions. Only visitors whose page says that they agreed to it are "
            "remembered. Without it, Smarter remembers nothing between chat sessions."
        ),
    )
    approval: Optional[SAMLLMClientSpecConfigApproval] = Field(
        default=None,
        description=(
            f"{class_identifier}.approval[object]. Optional. Tool calls that an approver of the account must allow "
            "before they run, and who the approvers are. The prompt waits for the decision, and finishes when it "
            "comes. Without it, the account's admins approve the calls that the tools' own resources require them to."
        ),
    )

    actions: Optional[SAMLLMClientSpecConfigActions] = Field(
        default=None,
        description=(
            f"{class_identifier}.actions[object]. Optional. Things that the LLM may do outside the chat, through the "
            "channels that the platform's operator set up, e.g. send an email to the addresses that the manifest "
            "gives. The LLM writes only what each one says. Without it, the LLM takes no actions."
        ),
    )
    agents: Optional[SAMLLMClientSpecConfigAgents] = Field(
        default=None,
        description=(
            f"{class_identifier}.agents[object]. Optional. Other LLMClients that the LLM may ask a question, each as "
            "a tool, e.g. a department's assistant. Each answers as its owner, with its own tools, guardrails and "
            "budgets, and is charged for its answer. Without it, the LLM asks no other LLMClient."
        ),
    )

    @model_validator(mode="after")
    def validate_profile_needs_feedback(self) -> "SAMLLMClientSpecConfig":
        """
        Reject a profile on an LLMClient whose chat takes no likes or dislikes, from which a profile is learned.

        :raises ValueError: If ``profile.enabled`` is true without ``feedback.buttons`` or ``feedback.swipe``.
        """
        profile = self.config_profile_enabled()
        if not profile:
            return self
        feedback = self.feedback
        if feedback is not None and (feedback.buttons or feedback.swipe):
            return self
        raise ValueError(
            "spec.config.profile is learned from likes and dislikes. Turn on spec.config.feedback.buttons or "
            "spec.config.feedback.swipe, or turn off spec.config.profile.enabled."
        )

    def config_profile_enabled(self) -> bool:
        """
        Whether the manifest turns profiles on.

        :returns: True if ``spec.config.profile.enabled`` is true.
        """
        if self.profile is None:
            return False
        return self.profile.enabled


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
        :func:`~smarter.lib.manifest.models.client_manifest_validation`, e.g. by apply. A manifest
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
