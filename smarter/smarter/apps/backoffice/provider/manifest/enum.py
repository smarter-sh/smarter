"""
The names of the fields of a Provider and its models, as code reads and writes them.

:class:`SAMProviderSpecKeys` names the fields of a Provider manifest's spec and status, which the Provider broker
(:mod:`smarter.apps.backoffice.provider.manifest.brokers.provider`) maps to and from the ``Provider`` model's fields.
:class:`ProviderModelEnum` names the settings of a Provider's model, e.g. its api key, base url and ``supports_*``
flags, which :mod:`smarter.apps.backoffice.provider.models` returns as a dictionary. Each name is the field's name in
the model, so that code never spells one out.
"""

from smarter.common.enum import SmarterEnumAbstract


###############################################################################
# Enums for manifest keys in error handlers and other on-screen messages
###############################################################################
class ProviderModelEnum(SmarterEnumAbstract):
    """
    The keys of a Provider model's settings, as ``get_model_for_provider()`` returns them.

    They are the keys of :class:`~smarter.apps.backoffice.provider.models.ProviderModelTypedDict`. The first four
    describe the model's Provider, and the others the model. Each ``SUPPORTS_`` member has the name of the ProviderModel
    field that claims the capability.
    """

    API_KEY = "api_key"
    """The Provider's API key, not masked."""

    PROVIDER_NAME = "provider_name"
    """The Provider's name."""

    PROVIDER_ID = "provider_id"
    """The Provider's id."""

    BASE_URL = "base_url"
    """The base url of the Provider's api."""

    MODEL = "model"
    """The model's name."""

    MAX_TOKENS = "max_completion_tokens"
    """The most tokens that an answer may have."""

    TEMPERATURE = "temperature"
    """The model's default sampling temperature."""

    TOP_P = "top_p"
    """The model's default nucleus sampling probability."""

    SUPPORTS_STREAMING = "supports_streaming"
    """Whether the model can stream its answer."""

    SUPPORTS_TOOLS = "supports_tools"
    """Whether the model can call tools."""

    SUPPORTS_TEXT_INPUT = "supports_text_input"
    """Whether the model reads text."""

    SUPPORTS_IMAGE_INPUT = "supports_image_input"
    """Whether the model reads images."""

    SUPPORTS_AUDIO_INPUT = "supports_audio_input"
    """Whether the model reads audio."""

    SUPPORTS_EMBEDDING = "supports_embedding"
    """Whether the model embeds texts as vectors."""

    SUPPORTS_FINE_TUNING = "supports_fine_tuning"
    """Whether the model can be fine-tuned."""

    SUPPORTS_SEARCH = "supports_search"
    """Whether the model can search."""

    SUPPORTS_CODE_INTERPRETER = "supports_code_interpreter"
    """Whether the model can run code."""

    SUPPORTS_IMAGE_GENERATION = "supports_image_generation"
    """Whether the model generates images."""

    SUPPORTS_AUDIO_GENERATION = "supports_audio_generation"
    """Whether the model generates speech."""

    SUPPORTS_TEXT_GENERATION = "supports_text_generation"
    """Whether the model generates text."""

    SUPPORTS_TRANSLATION = "supports_translation"
    """Whether the model translates."""

    SUPPORTS_SUMMARIZATION = "supports_summarization"
    """Whether the model summarizes."""


class SAMProviderSpecKeys(SmarterEnumAbstract):
    """
    The names of a Provider's fields, in the ``Provider`` model and in the broker's conversion of a manifest.

    They are in snake case, as the model has them. The manifest has the same names in camel case, e.g. ``baseUrl``. The
    Provider broker lists with them the fields that a manifest can't change, e.g. ``IS_ACTIVE``.
    """

    PROVIDER = "provider"
    """The section of the ``spec`` that describes the vendor and its api."""

    CONFIG = "config"
    """A configuration section, which the ``spec`` of a Provider doesn't have."""

    NAME = "name"
    """The Provider's name."""

    DESCRIPTION = "description"
    """The Provider's description."""

    STATUS = "status"
    """How the Provider's verification went: see ``ProviderStatus``."""

    IS_ACTIVE = "is_active"
    """Whether LLMClients can use the Provider."""

    IS_VERIFIED = "is_verified"
    """Whether the Provider passed its last verification."""

    IS_FEATURED = "is_featured"
    """Whether the Provider is featured."""

    IS_DEPRECATED = "is_deprecated"
    """Whether the Provider is deprecated."""

    IS_FLAGGED = "is_flagged"
    """Whether the Provider is flagged for review."""

    IS_SUSPENDED = "is_suspended"
    """Whether the Provider is suspended."""

    BASE_URL = "base_url"
    """The base url of the vendor's api."""

    API_KEY = "api_key"
    """The API key: in a manifest, the name of the Secret that holds it."""

    CONNECTIVITY_TEST_PATH = "connectivity_test_path"
    """The path, or the url, that the connectivity check requests."""

    LOGO = "logo"
    """The vendor's logo."""

    WEBSITE_URL = "website_url"
    """The vendor's website."""

    OWNERSHIP_REQUESTED = "ownership_requested"
    """The email address of a person who asked to take over the Provider."""

    CONTACT_EMAIL = "contact_email"
    """The vendor's contact email address."""

    CONTACT_EMAIL_VERIFIED = "contact_email_verified"
    """When the contact email address was verified."""

    SUPPORT_EMAIL = "support_email"
    """The vendor's support email address."""

    SUPPORT_EMAIL_VERIFIED = "support_email_verified"
    """When the support email address was verified."""

    DOCS_URL = "docs_url"
    """The vendor's documentation."""

    TERMS_OF_SERVICE_URL = "terms_of_service_url"
    """The vendor's terms of service."""

    PRIVACY_POLICY_URL = "privacy_policy_url"
    """The vendor's privacy policy."""

    TOS_ACCEPTED_AT = "tos_accepted_at"
    """When the terms of service were accepted."""

    TOS_ACCEPTED_BY = "tos_accepted_by"
    """The user who accepted the terms of service."""
