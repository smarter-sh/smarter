"""
Provides the Pydantic models of what the ``spec`` of every plugin's manifest has.

- :class:`SAMPluginCommonSpecSelector`: ``spec.selector``, when the plugin's tool is offered to the LLM;
- :class:`SAMPluginCommonSpecPrompt`: ``spec.prompt``, the LLM and its settings;
- :class:`SAMPluginCommonSpec`: the base class of each kind's ``spec``, with both.
"""

import os
import re
from typing import ClassVar, List, Optional

from pydantic import Field, field_validator, model_validator

from smarter.apps.backoffice.llmtool.manifest.enum import (
    SAMPluginCommonSpecPromptKeys,
    SAMPluginCommonSpecSelectorKeyDirectiveValues,
    SAMPluginCommonSpecSelectorKeys,
)
from smarter.apps.backoffice.provider.services.text_completion.const import (
    VALID_CHAT_COMPLETION_MODELS,
)
from smarter.apps.core.manifest.models import (
    AbstractSAMOwnedSpecBase,
    SmarterBasePydanticModel,
)
from smarter.common.conf import smarter_settings
from smarter.lib.django.validators import SmarterValidator
from smarter.lib.manifest.exceptions import SAMValidationError
from smarter.lib.manifest.system_role import (
    SMARTER_MAX_SYSTEM_ROLE_LENGTH,
    warn_if_long_system_role,
)

from .const import MANIFEST_KIND

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"
"""The name of this part of the manifest in the messages of validation errors, e.g. ``Plugin.spec``."""


class SAMPluginCommonSpecSelector(SmarterBasePydanticModel):
    """When a plugin's tool is offered to the LLM: always, or only for prompts that contain a search term."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".selector"

    directive: str = Field(
        ...,
        description=f"When the plugin's tool is offered to the LLM. One of: {SAMPluginCommonSpecSelectorKeyDirectiveValues.all()}.",
    )
    searchTerms: Optional[List[str]] = Field(
        None,
        description=(
            "The words that offer the tool to the LLM when one of them is in the prompt. Only with the directive "
            f"{SAMPluginCommonSpecSelectorKeyDirectiveValues.SEARCHTERMS.value}. Terms of one or two words "
            "work best, in a list of a few dozen at most."
        ),
    )

    @field_validator("directive")
    def validate_directive(cls, v) -> str:
        """
        Validate the selector's directive, which is case-sensitive.

        :param v: The directive, e.g. ``searchTerms``.
        :returns: The directive.
        :raises SAMValidationError: If it is not one of :class:`SAMPluginCommonSpecSelectorKeyDirectiveValues`.
        """
        if v not in SAMPluginCommonSpecSelectorKeyDirectiveValues.all():
            raise SAMValidationError(
                f"Invalid value found in {cls.class_identifier}.{SAMPluginCommonSpecSelectorKeys.DIRECTIVE.value}: '{v}'. "
                f"Must be one of {SAMPluginCommonSpecSelectorKeyDirectiveValues.all()}. "
                "These values are case-sensitive."
            )
        return v

    @field_validator("searchTerms")
    def validate_search_terms(cls, v) -> List[str]:
        """
        Validate each search term as a clean string, which may have spaces.

        :param v: The search terms, or None.
        :returns: The search terms.
        :raises SAMValidationError: If a search term has characters that are not URL friendly.
        """
        if isinstance(v, list):
            for search_term in v:
                if not re.match(SmarterValidator.VALID_CLEAN_STRING_WITH_SPACES, search_term):
                    raise SAMValidationError(
                        f"Invalid value found in {cls.class_identifier}.searchTerms: '{search_term}'. "
                        "Avoid using characters that are not URL friendly, like spaces and special ascii characters."
                    )
        return v

    @model_validator(mode="after")
    def validate_business_rules(self) -> "SAMPluginCommonSpecSelector":
        """
        Require ``searchTerms`` when the directive is ``searchTerms``, and forbid it otherwise.

        :returns: The selector.
        :raises SAMValidationError: If ``searchTerms`` is missing, or given for another directive.
        """
        err_desc_searchTerms_name = SAMPluginCommonSpecSelectorKeyDirectiveValues.SEARCHTERMS.value
        directive_name = SAMPluginCommonSpecSelectorKeys.DIRECTIVE.value

        # 1. searchTerms is required when directive is 'searchTerms'
        if (
            self.directive == SAMPluginCommonSpecSelectorKeyDirectiveValues.SEARCHTERMS.value
            and self.searchTerms is None
        ):
            raise SAMValidationError(
                f"{self.class_identifier}.{err_desc_searchTerms_name} is required when {self.class_identifier}.{directive_name} is '{err_desc_searchTerms_name}'"
            )

        # 2. searchTerms is not allowed when directive is 'always'
        if (
            self.directive != SAMPluginCommonSpecSelectorKeyDirectiveValues.SEARCHTERMS.value
            and self.searchTerms is not None
        ):
            raise SAMValidationError(
                f"found {self.class_identifier}.{directive_name} of '{self.directive}' but {self.class_identifier}.{err_desc_searchTerms_name} is only used when {self.class_identifier}.{directive_name} is '{err_desc_searchTerms_name}'"
            )

        return self


class SAMPluginCommonSpecPrompt(SmarterBasePydanticModel):
    """The LLM, and the settings, with which a prompt that uses the plugin is answered."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".prompt"

    DEFAULT_PROVIDER: ClassVar[str] = smarter_settings.llm_default_provider
    """The LLM provider of a manifest that gives none."""

    DEFAULT_MODEL: ClassVar[str] = smarter_settings.llm_default_model
    """The LLM of a manifest that gives none."""

    DEFAULT_TEMPERATURE: ClassVar[float] = smarter_settings.llm_default_temperature
    """The sampling temperature of a manifest that gives none."""

    DEFAULT_MAXTOKENS: ClassVar[int] = smarter_settings.llm_default_max_tokens
    """The limit of an answer's tokens of a manifest that gives none."""

    provider: str = Field(
        DEFAULT_PROVIDER,
        description=f"The name of the Provider whose LLM answers the prompt, e.g. openai. Defaults to {DEFAULT_PROVIDER}.",
    )
    systemRole: str = Field(
        ...,
        max_length=SMARTER_MAX_SYSTEM_ROLE_LENGTH,
        description=(
            "The instructions that tell the LLM how to use the data that the plugin returns. Specific instructions "
            f"give better answers. At most {SMARTER_MAX_SYSTEM_ROLE_LENGTH} characters."
        ),
    )
    model: str = Field(
        DEFAULT_MODEL,
        description=f"The model that answers the prompt. Defaults to {DEFAULT_MODEL}. One of: {VALID_CHAT_COMPLETION_MODELS}.",
    )
    temperature: float = Field(
        DEFAULT_TEMPERATURE,
        ge=0,
        le=1.0,
        description=(
            "How much the LLM's answers vary, from 0, the most predictable, to 1, the most creative. Defaults "
            f"to {DEFAULT_TEMPERATURE}."
        ),
    )
    maxTokens: int = Field(
        DEFAULT_MAXTOKENS,
        gt=0,
        description=f"The largest number of tokens in the LLM's answer. Defaults to {DEFAULT_MAXTOKENS}.",
    )

    @field_validator("provider")
    def validate_provider(cls, v) -> str:
        """
        Validate the LLM provider: only the default provider is accepted.

        :param v: The provider.
        :returns: The provider.
        :raises SAMValidationError: If it is not the default provider.
        """

        # TODO: This is a placeholder for the actual valid providers
        VALID_PROVIDERS = [smarter_settings.llm_default_provider]
        if v not in VALID_PROVIDERS:
            err_desc_me_name = SAMPluginCommonSpecPromptKeys.PROVIDER.value

            raise SAMValidationError(
                f"{cls.class_identifier}.{err_desc_me_name} not found in list of valid providers {VALID_PROVIDERS}"
            )

        return v

    @field_validator("systemRole")
    def validate_systemrole(cls, v) -> str:
        """
        Log a warning for a ``systemRole`` that is unusually long.

        Its maximum length is the field's ``max_length``, which Pydantic checks before this runs.

        :param v: The system prompt.
        :returns: The system prompt, unchanged.
        """
        return warn_if_long_system_role(v, f"{cls.class_identifier}.{SAMPluginCommonSpecPromptKeys.SYSTEMROLE.value}")

    @field_validator("model")
    def validate_model(cls, v) -> str:
        """
        Validate the LLM model.

        :param v: The model, or None for the default model.
        :returns: The model.
        :raises SAMValidationError: If it is not a valid chat completion model.
        """
        if v is None:
            return cls.DEFAULT_MODEL
        if v in VALID_CHAT_COMPLETION_MODELS:
            return v
        err_desc_me_name = SAMPluginCommonSpecPromptKeys.MODEL.value
        raise SAMValidationError(
            f"Invalid value found in {err_desc_me_name}: '{v}'. Must be one of {VALID_CHAT_COMPLETION_MODELS}"
        )


class SAMPluginCommonSpec(AbstractSAMOwnedSpecBase):
    """The ``spec`` fields that every kind of plugin has: its selector and its prompt settings."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    selector: SAMPluginCommonSpecSelector = Field(..., description="When the plugin's tool is offered to the LLM.")
    prompt: SAMPluginCommonSpecPrompt = Field(
        ...,
        description="The LLM, and the settings, with which a prompt that uses the plugin is answered.",
    )
