"""
The ``spec`` of a ``Provider`` manifest: what a Provider is, and how Smarter reaches it.

A Provider manifest declares an LLM vendor's api that Smarter sends prompts to. Its ``spec.provider``
(:class:`SAMProviderSpecProvider`) holds the vendor's name and contact details, the url of its api and the name of the
Secret that holds its API key, the api that it speaks (``openai-chat-completions`` or ``anthropic-messages``, ADR-045),
its default model and limits, and the urls of its terms, privacy policy and docs, which the Provider's verification
checks. The broker (:mod:`~smarter.apps.backoffice.provider.manifest.brokers.provider`) copies these fields into a
:class:`~smarter.apps.backoffice.provider.models.Provider`.
"""

import os
import re
from typing import ClassVar, Literal, Optional

from pydantic import EmailStr, Field, field_validator

from smarter.apps.core.manifest.models import (
    AbstractSAMOwnedSpecBase,
    SmarterBasePydanticModel,
)
from smarter.lib import logging
from smarter.lib.django import waffle
from smarter.lib.django.validators import SmarterValidator
from smarter.lib.manifest.exceptions import SAMValidationError

from .const import MANIFEST_KIND


# pylint: disable=W0613
def should_log(level):
    """
    Return whether this module logs: while the PROVIDER_LOGGING or PLUGIN_LOGGING waffle switch is on.

    :param level: The level of the message, not used.
    :returns: True if the module's messages are logged.
    """
    return waffle.switch_is_active(waffle.SmarterWaffleSwitches.PROVIDER_LOGGING) or waffle.switch_is_active(
        waffle.SmarterWaffleSwitches.PLUGIN_LOGGING
    )


logger = logging.getSmarterLogger(__name__, condition_func=should_log)

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"
"""The name of this module's models in their errors: ``Provider.spec``."""


class SAMProviderSpecProvider(SmarterBasePydanticModel):
    """
    The fields of a Provider: the vendor, its api, its API key's Secret, its default model, and its terms.

    Each one is copied into the field of the same name, in snake case, of
    :class:`~smarter.apps.backoffice.provider.models.Provider`.
    """

    name: str = Field(
        ...,
        description="The name of the Provider. Case sensitive. Must be unique and not empty, with no leading or trailing whitespace and no special characters. examples: 'OpenAI', 'GoogleAI', 'MetaAI'.",
    )
    description: Optional[str] = Field(
        None,
        description="A short description of the vendor and its models.",
    )
    base_url: Optional[str] = Field(
        None,
        description="The base URL of the vendor's API, e.g. https://api.openai.com/v1/.",
    )
    api_key: Optional[str] = Field(
        None,
        description="The name of the Secret that holds the API key for the vendor's API.",
    )
    api: Literal["openai-chat-completions", "anthropic-messages"] = Field(
        default="openai-chat-completions",
        description=(
            "The api that the Provider speaks: 'openai-chat-completions', OpenAI's v1/chat/completions, which most "
            "providers offer, or 'anthropic-messages', Anthropic's v1/messages. Smarter translates its requests into it."
        ),
    )
    connectivity_test_path: Optional[str] = Field(
        default="",
        description=(
            "The path, below base_url, that Smarter requests to test the connection and the API key, e.g. /models. "
            "It must answer a GET request with status 200."
        ),
    )
    logo: Optional[str] = Field(
        None,
        description="The URL of the vendor's logo.",
    )
    website_url: Optional[str] = Field(
        None,
        description="The URL of the vendor's website.",
    )
    contact_email: Optional[EmailStr] = Field(
        None,
        description="The email address for general questions to the vendor.",
    )
    support_email: Optional[EmailStr] = Field(
        None,
        description="The email address of the vendor's technical support.",
    )
    terms_of_service_url: Optional[str] = Field(
        None,
        description="The URL of the vendor's terms of service.",
    )
    docs_url: Optional[str] = Field(
        None,
        description="The URL of the vendor's API documentation.",
    )
    privacy_policy_url: Optional[str] = Field(
        None,
        description="The URL of the vendor's privacy policy.",
    )

    @field_validator("name")
    def validate_name(cls, v):
        """
        Strip the Provider name, and require it to be non-empty snake case.

        :param v: The name.
        :returns: The stripped name.
        :raises SAMValidationError: If the name is empty or not snake case.
        """
        v = str(v).strip()
        if not v:
            raise SAMValidationError("Provider name must not be empty.")
        if not re.match(SmarterValidator.VALID_SNAKE_CASE, v):
            raise SAMValidationError(f"""
                Provider name {v} must contain only letters, numbers and underscores, with no
                other special characters or spaces.
                examples: 'open_ai', 'google_ai', 'meta_ai', 'deep_seek',
                'anthropic', 'hugging_face'
                """)
        return v

    @field_validator("base_url")
    def validate_api_url(cls, v):
        """
        Require ``base_url``, when set, to be a valid URL.

        :param v: The API URL, or None.
        :returns: The value, unchanged.
        :raises SAMValidationError: If the value is not a valid URL.
        """
        if v is None or SmarterValidator.is_valid_url(v):
            return v
        raise SAMValidationError(f"Invalid API URL: {v}. Must be a valid URL.")

    @field_validator("api_key")
    def validate_api_key(cls, v):
        """
        Accept ``api_key`` unchanged.

        :param v: The name of the Secret that holds the api key.
        :returns: The value, unchanged.
        """
        return v

    @field_validator("connectivity_test_path")
    def validate_connectivity_test_path(cls, v):
        """
        Give ``connectivity_test_path`` a leading slash, and require a valid URL path.

        A trailing slash is kept, but never added: most vendors answer 404 to ``/models/``.

        :param v: The connectivity test path.
        :returns: The path, with a leading slash, or None if it is empty.
        :raises SAMValidationError: If the path is not a valid URL path.
        """
        v = SmarterValidator.leading_slash(v)
        if v is None or SmarterValidator.is_valid_url_path(v):
            return v
        raise SAMValidationError(f"Invalid connectivity test path: {v}. Must be a valid URL path.")

    @field_validator("logo")
    def validate_logo(cls, v):
        """
        Require ``logo``, when set, to be a valid URL.

        :param v: The logo URL, or None.
        :returns: The value, unchanged.
        :raises SAMValidationError: If the value is not a valid URL.
        """
        if v is None or SmarterValidator.is_valid_url(v):
            return v
        raise SAMValidationError(f"Invalid logo URL: {v}. Must be a valid URL.")

    @field_validator("website_url")
    def validate_website(cls, v):
        """
        Require ``website_url``, when set, to be a valid URL.

        :param v: The website URL, or None.
        :returns: The value, unchanged.
        :raises SAMValidationError: If the value is not a valid URL.
        """
        if v is None or SmarterValidator.is_valid_url(v):
            return v
        raise SAMValidationError(f"Invalid website_url URL: {v}. Must be a valid URL.")

    @field_validator("contact_email")
    def validate_contact_email(cls, v):
        """
        Require ``contact_email``, when set, to be a valid email address.

        :param v: The email address, or None.
        :returns: The value, unchanged.
        :raises SAMValidationError: If the value is not a valid email address.
        """
        if v is None or SmarterValidator.is_valid_email(v):
            return v
        raise SAMValidationError(f"Invalid contact email: {v}. Must be a valid email address.")

    @field_validator("support_email")
    def validate_support_email(cls, v):
        """
        Require ``support_email``, when set, to be a valid email address.

        :param v: The email address, or None.
        :returns: The value, unchanged.
        :raises SAMValidationError: If the value is not a valid email address.
        """
        if v is None or SmarterValidator.is_valid_email(v):
            return v
        raise SAMValidationError(f"Invalid support email: {v}. Must be a valid email address.")

    @field_validator("terms_of_service_url")
    def validate_terms_of_service_url(cls, v):
        """
        Require ``terms_of_service_url``, when set, to be a valid URL.

        :param v: The terms of service URL, or None.
        :returns: The value, unchanged.
        :raises SAMValidationError: If the value is not a valid URL.
        """
        if v is None or SmarterValidator.is_valid_url(v):
            return v
        raise SAMValidationError(f"Invalid terms of service URL: {v}. Must be a valid URL.")

    @field_validator("docs_url")
    def validate_docs_url(cls, v):
        """
        Require ``docs_url``, when set, to be a valid URL.

        :param v: The documentation URL, or None.
        :returns: The value, unchanged.
        :raises SAMValidationError: If the value is not a valid URL.
        """
        if v is None or SmarterValidator.is_valid_url(v):
            return v
        raise SAMValidationError(f"Invalid documentation URL: {v}. Must be a valid URL.")

    @field_validator("privacy_policy_url")
    def validate_privacy_policy_url(cls, v):
        """
        Require ``privacy_policy_url``, when set, to be a valid URL.

        :param v: The privacy policy URL, or None.
        :returns: The value, unchanged.
        :raises SAMValidationError: If the value is not a valid URL.
        """
        if v is None or SmarterValidator.is_valid_url(v):
            return v
        raise SAMValidationError(f"Invalid privacy policy URL: {v}. Must be a valid URL.")


class SAMProviderSpec(AbstractSAMOwnedSpecBase):
    """
    The ``spec`` of a ``Provider`` manifest.

    Its one field, ``provider``, is a :class:`SAMProviderSpecProvider`.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    provider: SAMProviderSpecProvider = Field(
        ..., description="The vendor, its API, and the Secret that holds the API key for it."
    )
