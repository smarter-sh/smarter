# pylint: disable=W0613,C0115
"""
The database models of Providers: the LLM vendors' apis that answer prompts, and their models.

A :class:`Provider` is an LLM vendor's api that Smarter sends prompts to, e.g. OpenAI's, Anthropic's, or a
self-hosted model's behind an OpenAI-compatible server. It is a SAM resource, declared by a ``Provider`` manifest and
owned by a user, and it holds what the harness needs to reach it: its base url, the Secret that holds its API key,
and the api that it speaks (:class:`ProviderApis`, ADR-045), plus the vendor's contact details and terms.

A Provider is checked before LLMClients may use it. :class:`ProviderVerification` records each check of the Provider
(:class:`ProviderVerificationTypes`: that its api answers, that its urls and emails work, that its terms were
accepted), and :class:`ProviderModel` lists the models that it offers, each with what it supports and its own
capability checks (:class:`ProviderModelVerification`). The checks run in a Celery task, and :class:`ProviderStatus`
is where the Provider stands.
"""

import datetime
import os
import urllib.parse
from collections.abc import Sequence
from typing import Optional, TypedDict

import httpx
from cache_results import cache_results
from django.conf import settings
from django.db import models

from smarter.apps.core.account.caching import (
    get_cached_account_for_user,
    get_cached_user_for_username,
    smarter_cached_objects,
)
from smarter.apps.core.account.models import (
    MetaDataWithOwnershipModel,
    MetaDataWithOwnershipModelManager,
    User,
    UserProfile,
)
from smarter.apps.core.secret.models import Secret
from smarter.common.exceptions import (
    SmarterBusinessRuleViolationError,
    SmarterConfigurationError,
    SmarterValueError,
)
from smarter.common.utils import mask_email, rfc1034_compliant_str
from smarter.lib import logging
from smarter.lib.django import waffle
from smarter.lib.django.models import TimestampedModel
from smarter.lib.django.shortcuts import reverse
from smarter.lib.typing import SmarterDictType

from .const import (
    ANTHROPIC_API_HOST,
    ANTHROPIC_VERSION,
    VERIFICATION_LEAD_TIME,
    VERIFICATION_LIFETIME,
)
from .manifest.enum import ProviderModelEnum
from .signals import (
    provider_activated,
    provider_deactivated,
    provider_deprecated,
    provider_flagged,
    provider_suspended,
    provider_undeprecated,
    provider_unflagged,
    provider_unsuspended,
    provider_verification_requested,
)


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

CONNECTIVITY_TIMEOUT = 10
"""Seconds that :meth:`Provider.test_connectivity` waits for the API."""

CACHE_TIMEOUT = int(60 / 2)  # 30 seconds
"""
Seconds that this module's functions, e.g. :func:`get_provider`, cache a Provider or a model: 30.

A prompt reads its Provider on every request, so the lookups are cached. The time is short so that a Provider that is
deactivated stops answering prompts soon after.
"""


class ProviderModelTypedDict(TypedDict):
    """
    The settings of one Provider's model, with its Provider's name, url and API key.

    :func:`get_model_for_provider` returns one, so that a caller can send the model a request without reading either
    row. Its keys are the values of :class:`~smarter.apps.backoffice.provider.manifest.enum.ProviderModelEnum`.
    ``api_key`` is the key itself, not masked, so the dictionary must never be logged.
    """

    api_key: str
    provider_name: str
    provider_id: int
    # None for a provider whose client uses its own default url.
    base_url: Optional[str]
    model: str
    max_completion_tokens: int
    temperature: float
    top_p: float
    supports_streaming: bool
    supports_tools: bool
    supports_text_input: bool
    supports_image_input: bool
    supports_audio_input: bool
    supports_embedding: bool
    supports_fine_tuning: bool
    supports_search: bool
    supports_code_interpreter: bool
    supports_image_generation: bool
    supports_audio_generation: bool
    supports_text_generation: bool
    supports_translation: bool
    supports_summarization: bool


class ProviderStatus(models.TextChoices):
    """
    The status of a Provider: how its verification went, or that it was suspended or deprecated.

    A Provider starts as ``UNVERIFIED``. :meth:`Provider.verify` makes it ``VERIFYING``, and the verification, which
    runs in a Celery task, makes it ``VERIFIED`` or ``FAILED``
    (:func:`~smarter.apps.backoffice.provider.verification.provider.verify_provider`). Only a ``VERIFIED`` Provider can
    be activated: see :attr:`Provider.can_activate`.
    """

    UNVERIFIED = "unverified", "Unverified"
    """The Provider has never been verified, or it was reset."""

    VERIFYING = "verifying", "Verifying"
    """A verification was requested and has not finished."""

    FAILED = "failed", "Verification Failed"
    """The last verification failed, which also deactivated the Provider."""

    VERIFIED = "verified", "Verified"
    """The Provider passed every check of its last verification."""

    SUSPENDED = "suspended", "Suspended"
    """An administrator suspended the Provider, which also deactivated it."""

    DEPRECATED = "deprecated", "Deprecated"
    """An administrator deprecated the Provider, which also deactivated it."""


class ProviderVerificationTypes(models.TextChoices):
    """
    The checks that a Provider's verification consists of.

    Each is one function of :mod:`smarter.apps.backoffice.provider.verification.provider`, and its result is one
    :class:`ProviderVerification` row.
    """

    API_CONNECTIVITY = "api_connectivity", "Api Connectivity"
    """The API answers a request that is authenticated with the Provider's API key."""

    LOGO = "logo", "Logo"
    """The Provider has a logo, which is a PNG, JPEG or SVG file."""

    CONTACT_EMAIL = "contact_email", "Contact Email"
    """The Provider has a contact email address, which has been verified."""

    SUPPORT_EMAIL = "support_email", "Support Email"
    """The Provider has a support email address, which has been verified."""

    WEBSITE_URL = "website_url", "Website URL"
    """The website url returns an HTML page."""

    TOS_URL = "tos_url", "Terms of Service URL"
    """The terms of service url returns an HTML page that contains "Terms of Service"."""

    DOCS_URL = "docs_url", "Documentation URL"
    """The documentation url returns an HTML page that contains "Documentation"."""

    PRIVACY_POLICY_URL = "privacy_policy_url", "Privacy Policy URL"
    """The privacy policy url returns an HTML page that contains "Privacy Policy"."""

    TOS_ACCEPTANCE = "tos_acceptance", "Terms of Service Acceptance"
    """A user accepted the vendor's terms of service, on a recorded date."""

    PRODUCTION_API_KEY = "production_api_key", "Production API Key"
    """The Provider has an API key, in the environment or in its Secret: see :meth:`Provider.resolve_api_key`."""


class ProviderModelVerificationTypes(models.TextChoices):
    """
    The capabilities of a Provider's model that its verification checks.

    Each is one function of :mod:`smarter.apps.backoffice.provider.verification.provider_model`, which runs only if the
    model claims the capability with the matching ``supports_*`` field, and its result is one
    :class:`ProviderModelVerification` row.
    """

    STREAMING = "streaming", "Streaming"
    """The model streams its answer (``supports_streaming``)."""

    TOOLS = "tools", "Tools"
    """The model accepts a request that offers it a tool (``supports_tools``)."""

    TEXT_INPUT = "text_input", "Text Input"
    """The model accepts a text prompt (``supports_text_input``)."""

    IMAGE_INPUT = "image_input", "Image Input"
    """The model accepts a prompt that contains an image (``supports_image_input``)."""

    AUDIO_INPUT = "audio_input", "Audio Input"
    """The Provider transcribes an audio file (``supports_audio_input``)."""

    FINE_TUNING = "fine_tuning", "Fine Tuning"
    """The Provider accepts a fine-tuning job of the model (``supports_fine_tuning``)."""

    SEARCH = "search", "Search"
    """The Provider's search endpoint, which OpenAI has withdrawn, so this check always fails (``supports_search``)."""

    CODE_INTERPRETER = "code_interpreter", "Code Interpreter"
    """The model is one of those known to have a code interpreter (``supports_code_interpreter``)."""

    TEXT_TO_IMAGE = "text_to_image", "Text to Image"
    """The model generates an image from a text prompt (``supports_image_generation``)."""

    TEXT_TO_AUDIO = "text_to_audio", "Text to Audio"
    """The model generates speech from text (``supports_audio_generation``)."""

    TEXT_TO_TEXT = "text_to_text", "Text to Text"
    """The model answers a text prompt with text (``supports_text_generation``)."""

    TRANSLATION = "translation", "Translation"
    """The model translates a word into Spanish (``supports_translation``)."""

    SUMMARIZATION = "summarization", "Summarization"
    """The model summarizes a paragraph in ten words or fewer (``supports_summarization``)."""


class ProviderApis(models.TextChoices):
    """
    The apis that a Provider may speak, each of which Smarter translates its requests into (ADR-045).

    Each has a :class:`~smarter.apps.backoffice.provider.services.text_completion.apis.base.ProviderApi`,
    found by its value in
    :data:`~smarter.apps.backoffice.provider.services.text_completion.apis.base.PROVIDER_APIS`.
    """

    OPENAI_CHAT_COMPLETIONS = "openai-chat-completions", "OpenAI Chat Completions"
    """OpenAI's Chat Completions api, which most LLM vendors and self-hosted servers also offer."""

    ANTHROPIC_MESSAGES = "anthropic-messages", "Anthropic Messages"
    """Anthropic's Messages api."""


class Provider(MetaDataWithOwnershipModel):
    """
    An LLM vendor's api that Smarter sends prompts to, declared by a ``Provider`` manifest.

    It holds where to send requests (:attr:`base_url`), the Secret that holds the API key, the api that the Provider
    speaks (:attr:`api`), the default model and its limits, and the vendor's contact details, urls and terms, which
    its verification checks.
    """

    class Meta:
        verbose_name = "Provider"
        verbose_name_plural = "Providers"

    objects = MetaDataWithOwnershipModelManager["Provider"]()

    status = models.CharField(
        max_length=32,
        choices=ProviderStatus,
        default=ProviderStatus.UNVERIFIED,
        blank=False,
        null=False,
    )
    # good things
    is_default = models.BooleanField(default=False, blank=False, null=False)
    is_active = models.BooleanField(default=False, blank=False, null=False)
    is_verified = models.BooleanField(default=False, blank=False, null=False)
    is_featured = models.BooleanField(default=False, blank=False, null=False)

    # bad things
    is_deprecated = models.BooleanField(default=False, blank=False, null=False)
    is_flagged = models.BooleanField(default=False, blank=False, null=False)
    is_suspended = models.BooleanField(default=False, blank=False, null=False)

    # connectivity
    base_url = models.URLField(max_length=255, blank=True, null=True, help_text="The base URL for the provider's API.")
    api_key = models.ForeignKey(
        Secret,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="provider_api_key",
        help_text="The API key for the provider.",
    )
    default_model = models.CharField(
        max_length=255, blank=True, null=True, help_text="The default model to use for the provider."
    )
    api = models.CharField(
        max_length=64,
        choices=ProviderApis,
        default=ProviderApis.OPENAI_CHAT_COMPLETIONS,
        blank=False,
        null=False,
        help_text="The api that the provider speaks, into which Smarter translates its requests.",
    )
    connectivity_test_path = models.CharField(
        max_length=255,
        default="",
        blank=True,
        null=True,
        help_text="The URL to test connectivity with the provider's API.",
    )

    # Provider metadata
    logo = models.ImageField(
        upload_to="provider/provider_logos/",
        blank=True,
        null=True,
        help_text="The logo of the provider.",
    )
    website_url = models.URLField(
        max_length=255, blank=True, null=True, help_text="The website_url URL of the provider."
    )
    ownership_requested = models.EmailField(
        max_length=255,
        blank=True,
        null=True,
        help_text="The email address of an alternative contact who has requested to take ownership of the provider.",
    )
    contact_email = models.EmailField(
        max_length=255, blank=True, null=True, help_text="The contact email of the provider."
    )
    contact_email_verified = models.DateTimeField(
        blank=True,
        null=True,
        help_text="The date and time when the contact email was verified.",
    )
    support_email = models.EmailField(
        max_length=255, blank=True, null=True, help_text="The support email of the provider."
    )
    support_email_verified = models.DateTimeField(
        blank=True,
        null=True,
        help_text="The date and time when the support email was verified.",
    )
    docs_url = models.URLField(
        max_length=255, blank=True, null=True, help_text="The documentation URL of the provider."
    )
    terms_of_service_url = models.URLField(
        max_length=255, blank=True, null=True, help_text="The terms of service URL of the provider."
    )
    privacy_policy_url = models.URLField(
        max_length=255, blank=True, null=True, help_text="The privacy policy URL of the provider."
    )
    tos_accepted_at = models.DateTimeField(
        blank=True, null=True, help_text="The date and time when the terms of service were accepted."
    )
    tos_accepted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="tos_accepted_by",
        help_text="The user who accepted the terms of service.",
    )

    @property
    def is_billable_resource(self) -> bool:
        """
        Return whether the Provider's use is charged: always True.

        :returns: True.
        """
        return True

    @property
    def manifest_url(self) -> Optional[str]:
        """
        Return the path of the Provider's page in the web console, which shows its manifest.

        :returns: The path, whose last part is the Provider's hashed id, e.g. ``/provider/providers/<hashed_id>/``.
        """
        # pylint: disable=C0415
        from .urls import ProviderReverseNames

        return reverse(
            f"{ProviderReverseNames.namespace}:{ProviderReverseNames.detailview}",
            kwargs={"hashed_id": self.hashed_id},  # type: ignore
        )

    @property
    def is_official_provider(self) -> bool:
        """
        Return whether this is one of Smarter's built-in Providers, which the Smarter admin owns.

        :returns: True if the Provider's owner is the Smarter admin.
        """
        return self.user_profile == smarter_cached_objects.smarter_admin_user_profile

    @property
    def tos_accepted(self) -> bool:
        """
        Return whether the vendor's terms of service were accepted.

        :returns: True if both the date and the user of the acceptance are recorded.
        """
        return self.tos_accepted_at is not None and self.tos_accepted_by is not None

    def production_api_key(self, mask: bool = True) -> str:
        """
        Return the Provider's production API key, which is read from the environment.

        The environment variable is the Provider's name in upper case, followed by ``_API_KEY``.
        :attr:`authorization_header` prefers this key to the Provider's Secret.

        .. code-block:: python

            provider.name  # openai
            provider.production_api_key()  # ********
            provider.production_api_key(mask=False)  # the value of OPENAI_API_KEY

        :param mask: Whether to return ``********`` in place of the key. Pass False only to authenticate a request.
        :returns: The key, or its mask.
        :raises SmarterConfigurationError: If the environment variable is not set.
        """
        api_key_name = f"{self.name.upper()}_API_KEY"
        api_key = os.environ.get(api_key_name)
        if api_key is None:
            raise SmarterConfigurationError(
                f"Production API key for provider {self.name} was accessed but is not set in environment variables."
            )
        return api_key if not mask else "********"

    def resolve_api_key(self) -> Optional[str]:
        """
        Return the API key that authenticates Smarter's requests to the Provider.

        It is the production API key, when the environment holds one (see :meth:`production_api_key`), or else the value
        of the Secret in :attr:`api_key`. The key is returned unmasked, so it must never be logged.

        :returns: The key, or None if the Provider has neither.
        """
        try:
            return self.production_api_key(mask=False)
        except SmarterConfigurationError:
            if self.api_key:
                return self.api_key.get_secret()
        return None

    @property
    def authorization_header(self) -> SmarterDictType:
        """
        Return the headers that authenticate a request to the provider's api, in the form that its api takes.

        The key comes from :meth:`resolve_api_key`. Each api authenticates its own way, e.g. OpenAI's with a bearer token, so the headers come from the Provider's
        :class:`~smarter.apps.backoffice.provider.services.text_completion.apis.base.ProviderApi`.

        :returns: The headers, or an empty dictionary when the Provider has no api key.
        """
        # pylint: disable=import-outside-toplevel
        from .services.text_completion.apis.base import (
            build_provider_api,
        )

        api_key = self.resolve_api_key()
        if not api_key:
            return {}
        provider_api = build_provider_api(self.api, self.base_url, api_key)
        headers: SmarterDictType = dict(provider_api.auth_headers())
        return headers

    @property
    def can_activate(self) -> bool:
        """
        Return whether the Provider meets every condition of :meth:`activate`.

        It must be ``VERIFIED``, with its terms of service accepted, and must not be deprecated, suspended or flagged.

        :returns: True if the Provider can be activated.
        """
        return (
            self.status == ProviderStatus.VERIFIED
            and not self.is_deprecated
            and not self.is_suspended
            and not self.is_flagged
            and self.tos_accepted
            and self.tos_accepted_at is not None
            and self.tos_accepted_by is not None
        )

    @property
    def rfc1034_compliant_name(self) -> Optional[str]:
        """
        Return the Provider's name in a form that is valid in a url or a DNS label (RFC 1034).

        .. code-block:: python

            provider.name  # Acme_LLM
            provider.rfc1034_compliant_name  # acme-llm

        :returns: The name, or None if the Provider has none.
        """
        if self.name:
            return rfc1034_compliant_str(self.name)
        return None

    @property
    def connectivity_test_url(self) -> str:
        """
        Return the url that :meth:`test_connectivity` requests: :attr:`connectivity_test_path`, below :attr:`base_url`.

        A leading slash in the path doesn't remove the path of the base url, as :func:`urllib.parse.urljoin` would.

        .. code-block:: python

            provider.base_url  # https://api.openai.com/v1/
            provider.connectivity_test_path  # /models
            provider.connectivity_test_url  # https://api.openai.com/v1/models

        :returns: The url, or the base url itself if the Provider has no connectivity test path.
        :raises SmarterValueError: If the Provider has no base url.
        """
        if not self.base_url:
            raise SmarterValueError("base_url is not set for this provider.")
        path = (self.connectivity_test_path or "").lstrip("/")
        if not path:
            return self.base_url
        base_url = self.base_url.rstrip("/")
        return f"{base_url}/{path}"

    def test_connectivity(self) -> bool:
        """
        Test the Provider's API and its API key, with a GET of :attr:`connectivity_test_url`.

        The request goes through
        :func:`~smarter.apps.backoffice.provider.egress.provider_http_client`, so a custom Provider's host is called
        through the tool worker (ADR-038). A Provider without an API key is called without authentication.

        :returns: True if the API answers 200; False otherwise, including on a network error.
        :raises SmarterValueError: If the Provider has no base url.
        """
        # pylint: disable=import-outside-toplevel
        from .egress import provider_http_client

        url = self.connectivity_test_url
        headers: SmarterDictType = {}
        if self.api_key is not None:
            logger.info(
                "verifying API connectivity and key for %s with URL: %s",
                self.name,
                url,
            )
            headers = self.authorization_header
            if urllib.parse.urlsplit(url).hostname == ANTHROPIC_API_HOST:
                # Anthropic's models endpoint refuses a request without this header, even from a Provider that speaks
                # Anthropic's OpenAI-compatible api, whose own headers don't include it.
                headers.setdefault("anthropic-version", ANTHROPIC_VERSION)
        else:
            logger.info(
                "verifying API connectivity for %s with URL: %s",
                self.name,
                url,
            )
        try:
            response = provider_http_client().get(url, headers=headers, timeout=CONNECTIVITY_TIMEOUT)
        except httpx.HTTPError as exc:
            logger.error(
                "Got an unexpected error testing API URL and key verification for %s failed: %s",
                self.name,
                exc,
            )
            return False
        if response.status_code == 200:
            return True
        logger.error(
            "API URL and key verification for %s failed with status code: %s",
            self.name,
            response.status_code,
        )
        return False

    def verify(self):
        """
        Request the verification of the Provider, which runs in a Celery task.

        It sets the status to ``VERIFYING`` and sends the signal ``provider_verification_requested``, whose receiver
        queues the task. ``is_active`` and ``is_verified`` keep their values until the task ends, so a Provider that is
        in use stays in use while it is verified again.
        """
        self.status = ProviderStatus.VERIFYING
        self.save()
        provider_verification_requested.send(
            sender=self.__class__,
            instance=self,
        )

    def activate(self):
        """
        Activate the Provider, so that LLMClients can use it, and send the signal ``provider_activated``.

        An active Provider is left as it is. A Provider that can't be activated is deactivated if it was active, and an
        error says why.

        :raises SmarterValueError: If the Provider doesn't meet a condition of :attr:`can_activate`.
        """
        if not self.can_activate:
            self._deactivate_and_raise_why_not_activatable()
        if not self.is_active:
            self.is_active = True
            self.save()
            provider_activated.send(
                sender=self.__class__,
                instance=self,
            )

    def _deactivate_and_raise_why_not_activatable(self) -> None:
        """
        Deactivate a provider that cannot be activated, and raise the first reason why it can't.

        When none of the reasons holds, it returns, and :meth:`activate` activates the provider.

        :raises SmarterValueError: If the provider is deprecated, suspended or flagged, its terms of service
            were not accepted, or it is not verified.
        """
        if self.is_active:
            self.deactivate()
        if self.is_deprecated:
            raise SmarterValueError("Provider is deprecated and cannot be activated.")
        if self.is_suspended:
            raise SmarterValueError("Provider is suspended and cannot be activated.")
        if self.is_flagged:
            raise SmarterValueError("Provider is flagged and cannot be activated.")
        if not self.tos_accepted:
            raise SmarterValueError("Terms of service must be accepted before activation.")
        if self.tos_accepted_at is None:
            raise SmarterValueError("Terms of service acceptance date must be set before activation.")
        if self.tos_accepted_by is None:
            raise SmarterValueError("Terms of service acceptance user must be set before activation.")
        if self.status != ProviderStatus.VERIFIED:
            raise SmarterValueError("Provider must be verified before activation.")

    def deactivate(self):
        """
        Deactivate the Provider, so that no LLMClient can use it, and send the signal ``provider_deactivated``.

        Its other fields, e.g. its status, keep their values.
        """
        self.is_active = False
        self.save()
        provider_deactivated.send(
            sender=self.__class__,
            instance=self,
        )

    def suspend(self):
        """
        Suspend the Provider: set its status to ``SUSPENDED``, and deactivate it.

        It sends the signals ``provider_deactivated`` and ``provider_suspended``.
        """
        self.status = ProviderStatus.SUSPENDED
        self.is_suspended = True
        self.save()
        self.deactivate()
        provider_suspended.send(
            sender=self.__class__,
            instance=self,
        )

    def unsuspend(self):
        """
        End the Provider's suspension, and send the signal ``provider_unsuspended``.

        The Provider is reset, so it must be verified again before it can be activated: see :meth:`reset`.
        """
        self.reset()
        provider_unsuspended.send(
            sender=self.__class__,
            instance=self,
        )

    def deprecate(self):
        """
        Deprecate the Provider: set its status to ``DEPRECATED``, and deactivate it.

        It sends the signals ``provider_deactivated`` and ``provider_deprecated``.
        """
        self.status = ProviderStatus.DEPRECATED
        self.is_deprecated = True
        self.save()
        self.deactivate()
        provider_deprecated.send(
            sender=self.__class__,
            instance=self,
        )

    def undeprecate(self):
        """
        End the Provider's deprecation, and send the signal ``provider_undeprecated``.

        The Provider is reset, so it must be verified again before it can be activated: see :meth:`reset`.
        """
        self.reset()
        provider_undeprecated.send(
            sender=self.__class__,
            instance=self,
        )

    def flag(self):
        """
        Flag the Provider for review, and deactivate it.

        Its status keeps its value, so that :meth:`unflag` can activate a verified Provider again. It sends the signals
        ``provider_deactivated`` and ``provider_flagged``.
        """
        self.is_flagged = True
        self.save()
        self.deactivate()
        provider_flagged.send(
            sender=self.__class__,
            instance=self,
        )

    def unflag(self):
        """
        Remove the Provider's flag, and send the signal ``provider_unflagged``.

        A Provider that meets the conditions of :attr:`can_activate` is activated again. Any other is reset: see
        :meth:`reset`.
        """
        self.is_flagged = False
        self.save()
        if self.can_activate:
            self.activate()
        else:
            self.reset()
        provider_unflagged.send(
            sender=self.__class__,
            instance=self,
        )

    def reset(self):
        """
        Return the Provider to its initial state: unverified, inactive, and neither deprecated, flagged nor suspended.

        Its verifications are kept, so those that are still valid are not run again by the next :meth:`verify`.
        """
        self.status = ProviderStatus.UNVERIFIED
        self.is_active = False
        self.is_verified = False
        self.is_deprecated = False
        self.is_flagged = False
        self.is_suspended = False
        self.save()

    @classmethod
    def get_cached_provider_by_account_id_and_name(
        cls, invalidate: Optional[bool] = False, account_id: Optional[int] = None, name: Optional[str] = None
    ) -> Optional["Provider"]:
        """
        Get a cached provider by account ID and name.

        :param invalidate: If True, invalidate the cached entry before reading it, so that it is
            fetched from the database again.
        :param account_id: The id of the Account that owns the provider.
        :param name: The provider's name.
        :returns: The provider, or None if the account has no provider with this name.
        """

        @cache_results()
        def cached_provider_by_account_id_and_name(account_id: int, name: str) -> Optional["Provider"]:
            try:
                logger.debug(
                    "cache miss for account_id: %s, name: %s",
                    account_id,
                    name,
                )
                retval = cls.objects.get(user_profile__account__id=account_id, name=name)
                logger.debug(
                    "fetched and cached provider for account_id: %s, name: %s",
                    account_id,
                    name,
                )
                return retval
            except cls.DoesNotExist:
                logger.debug(
                    "no provider found for account_id: %s, name: %s",
                    account_id,
                    name,
                )
                return None

        # without both, the lookup can only miss.
        if account_id is None or not name:
            return None

        if invalidate:
            cached_provider_by_account_id_and_name.invalidate(account_id, name)

        provider = cached_provider_by_account_id_and_name(account_id, name)
        return provider

    @classmethod
    def get_cached_providers_for_user(
        cls, invalidate: Optional[bool] = False, user: Optional[User] = None
    ) -> Sequence["Provider"]:
        """
        Get the cached providers that a user may read.

        :param invalidate: If True, invalidate the cached user profile and providers before
            reading them, so that they are fetched from the database again.
        :param user: The user.
        :returns: The providers the user has read permission for, or an empty list if the user has
            no UserProfile.
        """

        @cache_results()
        def cached_providers_by_user_id(user_id: int) -> Sequence["Provider"]:
            logger.debug("cache miss for user_id: %s", user_id)
            retval = Provider.objects.with_read_permission_for(user_profile.user)
            logger.debug("fetched and cached providers for user_id: %s", user_id)
            return list(retval) if retval else []

        try:
            user_profile = UserProfile.get_cached_object(invalidate=invalidate, user=user)
        except UserProfile.DoesNotExist:
            logger.error(
                "UserProfile does not exist for user: %s. This is a bug.",
                user,
            )
            return []

        if invalidate and user_profile:
            cached_providers_by_user_id.invalidate(user_profile.user.pk)

        if user_profile:
            return cached_providers_by_user_id(user_profile.user.pk)
        return []

    @classmethod
    def get_cached_provider_by_user_and_name(
        cls, invalidate: Optional[bool] = False, user: Optional[User] = None, name: Optional[str] = ""
    ) -> Optional["Provider"]:
        """
        Return the Provider of this name that the user's account owns.

        It is :meth:`get_cached_provider_by_account_id_and_name`, for the account of a user.

        :param invalidate: If True, discard the cached account and Provider first, so that both are read from the
            database.
        :param user: The user whose account owns the Provider.
        :param name: The Provider's name.
        :returns: The Provider, or None if the user has no account, or the account has no Provider of this name.
        """

        account = get_cached_account_for_user(invalidate=invalidate, user=user)
        if not account:
            return None
        return cls.get_cached_provider_by_account_id_and_name(invalidate=invalidate, account_id=account.id, name=name)  # type: ignore

    def validate(self) -> None:
        """Accept every Provider: it has no rules of its own to check before it is saved."""

    def __str__(self) -> str:
        """String representation of the provider."""
        return f"{self.name} ({self.user_profile}) - {self.status}"


class ProviderModel(TimestampedModel):
    """
    A model that a Provider offers, e.g. ``gpt-5`` or ``claude-sonnet-5-5``.

    Its ``supports_*`` flags say what it can do, e.g. tools, streaming or image input, and its verifications
    (:class:`ProviderModelVerification`) check them. One of a Provider's models may be its default.
    """

    class Meta:
        verbose_name = "Provider Model"
        verbose_name_plural = "Provider Models"
        constraints = [
            models.UniqueConstraint(fields=["provider", "name"], name="provider_providermodel_unique"),
        ]

    provider = models.ForeignKey(Provider, on_delete=models.CASCADE, blank=False, null=False)
    name = models.CharField(max_length=255, blank=False, null=False)
    description = models.TextField(blank=True, null=True)

    # good things
    is_default = models.BooleanField(default=False, blank=False, null=False)
    is_active = models.BooleanField(default=False, blank=False, null=False)

    # bad things
    is_deprecated = models.BooleanField(default=False, blank=False, null=False)
    is_flagged = models.BooleanField(default=False, blank=False, null=False)
    is_suspended = models.BooleanField(default=False, blank=False, null=False)

    # model configuration
    max_completion_tokens = models.PositiveIntegerField(default=4096, blank=False, null=False)
    temperature = models.FloatField(default=0.7, blank=False, null=False)
    top_p = models.FloatField(default=1.0, blank=False, null=False)

    #: The most tokens that one request and its answer may hold together, or null when Smarter doesn't know it.
    #: ``initialize_providers`` reads it from the vendor's model listing, when the vendor reports it, and the
    #: harness writes it when the model rejects a request as longer than its window. See
    #: :mod:`smarter.apps.backoffice.harness.base.compaction`.
    #: Example: 200000
    context_window = models.PositiveIntegerField(blank=True, null=True, default=None)

    # verifiable features - defaults to True
    supports_text_input = models.BooleanField(default=True, blank=False, null=False)
    supports_text_generation = models.BooleanField(default=True, blank=False, null=False)
    supports_translation = models.BooleanField(default=True, blank=False, null=False)
    supports_summarization = models.BooleanField(default=True, blank=False, null=False)

    # verifiable features - defaults to False
    supports_streaming = models.BooleanField(default=False, blank=False, null=False)
    supports_tools = models.BooleanField(default=False, blank=False, null=False)
    supports_image_input = models.BooleanField(default=False, blank=False, null=False)
    supports_audio_input = models.BooleanField(default=False, blank=False, null=False)
    supports_embedding = models.BooleanField(default=False, blank=False, null=False)
    supports_fine_tuning = models.BooleanField(default=False, blank=False, null=False)
    supports_search = models.BooleanField(default=False, blank=False, null=False)
    supports_code_interpreter = models.BooleanField(default=False, blank=False, null=False)
    supports_image_generation = models.BooleanField(default=False, blank=False, null=False)
    supports_audio_generation = models.BooleanField(default=False, blank=False, null=False)

    def __str__(self) -> str:
        """String representation of the model."""
        return f"{self.provider.name} - {self.name}"


# ------------------------------------------------------------------------------
# Verification history for providers and provider models
# ------------------------------------------------------------------------------
class ProviderVerification(TimestampedModel):
    """
    One check of a Provider, of one :class:`ProviderVerificationTypes`, and its result.

    E.g. that its api answers, or that its terms of service url works. A failed check keeps its error message.
    """

    class Meta:
        verbose_name = "Provider Verification"
        verbose_name_plural = "Provider Verifications"
        constraints = [
            models.UniqueConstraint(
                fields=["provider", "verification_type"], name="provider_providerverification_unique"
            ),
        ]

    provider = models.ForeignKey(Provider, on_delete=models.CASCADE, blank=False, null=False)
    verification_type = models.CharField(
        max_length=32,
        choices=ProviderVerificationTypes,
        default=ProviderVerificationTypes.API_CONNECTIVITY,
        blank=False,
        null=False,
    )
    is_successful = models.BooleanField(default=False, blank=False, null=False)
    error_message = models.TextField(blank=True, null=True)

    @property
    def is_valid(self) -> bool:
        """
        Return whether the check succeeded less than ``VERIFICATION_LIFETIME`` seconds ago.

        A check with a valid result need not run again. A verification saved within the last second has an
        ``elapsed_updated`` of 0, which is valid.

        :returns: True if the result still holds. A failed check, or a row that has not been saved, is never valid.
        """
        if self.elapsed_updated is None:
            return False
        return self.is_successful and self.elapsed_updated < VERIFICATION_LIFETIME

    @property
    def next_verification(self) -> Optional[datetime.datetime]:
        """
        Return when the check is due again: ``VERIFICATION_LEAD_TIME`` seconds before its result expires.

        :returns: The time, or None for a verification that has not been saved yet.
        """
        if self.updated_at is None:
            return None
        return self.updated_at + datetime.timedelta(seconds=VERIFICATION_LIFETIME - VERIFICATION_LEAD_TIME)

    def __str__(self) -> str:
        """String representation of the verification."""
        return f"{self.provider.name} - {self.verification_type}: {'Success' if self.is_successful else 'Failed'}"


class ProviderModelVerification(TimestampedModel):
    """
    One capability check of a Provider's model, of one :class:`ProviderModelVerificationTypes`, and its result.

    E.g. that the model accepts tools, or streams its answers. A failed check keeps its error message.
    """

    class Meta:
        verbose_name = "Provider Model Verification"
        verbose_name_plural = "Provider Model Verifications"
        constraints = [
            models.UniqueConstraint(
                fields=["provider_model", "verification_type"], name="provider_providermodelverification_unique"
            ),
        ]

    provider_model = models.ForeignKey(ProviderModel, on_delete=models.CASCADE, blank=False, null=False)
    verification_type = models.CharField(
        max_length=32,
        choices=ProviderModelVerificationTypes,
        default=ProviderModelVerificationTypes.TEXT_INPUT,
        blank=False,
        null=False,
    )
    is_successful = models.BooleanField(default=False, blank=False, null=False)
    error_message = models.TextField(blank=True, null=True)

    @property
    def is_valid(self) -> bool:
        """
        Return whether the check succeeded less than ``VERIFICATION_LIFETIME`` seconds ago.

        A check with a valid result need not run again. A verification saved within the last second has an
        ``elapsed_updated`` of 0, which is valid.

        :returns: True if the result still holds. A failed check, or a row that has not been saved, is never valid.
        """
        if self.elapsed_updated is None:
            return False
        return self.is_successful and self.elapsed_updated < VERIFICATION_LIFETIME

    @property
    def next_verification(self) -> Optional[datetime.datetime]:
        """
        Return when the check is due again: ``VERIFICATION_LEAD_TIME`` seconds before its result expires.

        :returns: The time, or None for a verification that has not been saved yet.
        """
        if self.updated_at is None:
            return None
        return self.updated_at + datetime.timedelta(seconds=VERIFICATION_LIFETIME - VERIFICATION_LEAD_TIME)

    def __str__(self) -> str:
        """String representation of the verification."""
        return f"{self.provider_model.name} - {self.verification_type}: {'Success' if self.is_successful else 'Failed'}"


@cache_results(timeout=CACHE_TIMEOUT)
def get_provider(provider_name: str) -> Provider:
    """
    Return the active Provider of this name, whoever owns it.

    It checks no permission: :func:`get_cached_active_provider_for_user` returns only a Provider that a user may read.
    The result is cached for :data:`CACHE_TIMEOUT` seconds.

    :param provider_name: The Provider's name, e.g. ``openai``.
    :returns: The Provider.
    :raises SmarterValueError: If no Provider has this name.
    :raises SmarterBusinessRuleViolationError: If the Provider, or the account that owns it, is not active.
    """

    try:
        provider = Provider.objects.get(name=provider_name)
    except Provider.DoesNotExist as e:
        raise SmarterValueError(f"Provider {provider_name} does not exist.") from e

    if not provider.user_profile.account.is_active:
        raise SmarterBusinessRuleViolationError(
            f"Provider account {provider.user_profile.account.account_number} is not active."
        )

    # the Provider might be inactive for a variety of reasons: suspended, flagged, deprecated, or something else.
    # We don't care why we just want to know if it is active or not.
    if not provider.is_active:
        raise SmarterBusinessRuleViolationError(f"Provider {provider_name} is not active.")

    logger.debug("Fetched and cached provider %s for provider_name: %s", provider, provider_name)
    return provider


@cache_results(timeout=CACHE_TIMEOUT)
def get_cached_active_provider_for_user(provider_name: str, username: str) -> Optional[Provider]:
    """
    Return the active Provider of this name that the user may read, or None.

    Prompts and guardrails look up their Provider on every request, so the result is cached for :data:`CACHE_TIMEOUT`
    seconds.

    .. code-block:: python

        provider = get_cached_active_provider_for_user("openai", request.user.username)

    :param provider_name: The Provider's name.
    :param username: The username of the user who reads the Provider.
    :returns: The Provider, or None if there is no such active Provider that the user may read.
    """
    try:
        user = get_cached_user_for_username(username=username)
    except User.DoesNotExist:
        return None
    provider = Provider.objects.filter(is_active=True, name=provider_name).with_read_permission_for(user).first()  # type: ignore[attr-defined]
    logger.debug(
        "Fetched and cached provider %s for provider_name: %s, username: %s",
        provider,
        provider_name,
        mask_email(username),
    )
    return provider


@cache_results(timeout=CACHE_TIMEOUT)
def get_providers() -> list[Provider]:
    """
    Return every active Provider, whoever owns it, with its owner and account already read.

    It checks no permission. The result is cached for :data:`CACHE_TIMEOUT` seconds.

    :returns: The Providers, or an empty list if none is active.
    """
    try:
        providers = Provider.objects.filter(is_active=True).select_related(
            "user_profile", "user_profile__account", "user_profile__user"
        )
    except Provider.DoesNotExist as e:
        raise SmarterValueError("No active providers found.") from e

    logger.debug("Fetched and cached providers: %s", list(providers))
    return list(providers)


@cache_results(timeout=CACHE_TIMEOUT)
def get_model_for_provider(provider_name: str, model_name: Optional[str] = None) -> ProviderModelTypedDict:
    """
    Return the settings of one of a Provider's active models, with the Provider's url and production API key.

    The result is cached for :data:`CACHE_TIMEOUT` seconds.

    .. code-block:: python

        model = get_model_for_provider("openai", "gpt-5.5")
        model["base_url"]  # https://api.openai.com/v1/
        model["supports_tools"]  # True

    :param provider_name: The Provider's name, e.g. ``openai``.
    :param model_name: The model's name, or None for the Provider's default model.
    :returns: The model's settings. They contain the API key itself, so never log them.
    :raises SmarterValueError: If there is no such Provider or model, or the Provider has no default model.
    :raises SmarterBusinessRuleViolationError: If the Provider, its owner's account, or the model is not active.
    :raises SmarterConfigurationError: If the environment has no production API key for the Provider.
    """
    provider = get_provider(provider_name=provider_name)

    # the Provider might be inactive for a variety of reasons: suspended, flagged, deprecated, or something else.
    # We don't care why we just want to know if it is active or not.
    if not provider.is_active:
        raise SmarterBusinessRuleViolationError(f"Provider {provider_name} is not active.")

    # 3.) get the model for the provider
    if model_name is not None:
        try:
            model = ProviderModel.objects.get(provider=provider, name=model_name)
        except ProviderModel.DoesNotExist as e:
            raise SmarterValueError(f"Model {model_name} for provider {provider_name} does not exist.") from e
    else:
        try:
            model = ProviderModel.objects.get(provider=provider, is_default=True)
        except ProviderModel.DoesNotExist as e:
            raise SmarterValueError(f"No default model found for provider {provider_name}.") from e

    # The model is periodically re-verified and is therefore subject to being inactived if any of
    # it's verification tests fail.
    # Again, we don't care why it is inactive, we just want to know if it is active or not.
    if not model.is_active:
        raise SmarterBusinessRuleViolationError(f"Model {model_name} for provider {provider_name} is not active.")

    logger.debug("Fetched and cached model %s for provider_name: %s, model_name: %s", model, provider_name, model_name)
    return {
        ProviderModelEnum.API_KEY.value: provider.production_api_key(mask=False),
        ProviderModelEnum.PROVIDER_NAME.value: provider.name,
        ProviderModelEnum.PROVIDER_ID.value: provider.id,  # type: ignore[union-attr]
        ProviderModelEnum.BASE_URL.value: provider.base_url,
        ProviderModelEnum.MODEL.value: model.name,
        ProviderModelEnum.MAX_TOKENS.value: model.max_completion_tokens,
        ProviderModelEnum.TEMPERATURE.value: model.temperature,
        ProviderModelEnum.TOP_P.value: model.top_p,
        ProviderModelEnum.SUPPORTS_STREAMING.value: model.supports_streaming,
        ProviderModelEnum.SUPPORTS_TOOLS.value: model.supports_tools,
        ProviderModelEnum.SUPPORTS_TEXT_INPUT.value: model.supports_text_input,
        ProviderModelEnum.SUPPORTS_IMAGE_INPUT.value: model.supports_image_input,
        ProviderModelEnum.SUPPORTS_AUDIO_INPUT.value: model.supports_audio_input,
        ProviderModelEnum.SUPPORTS_EMBEDDING.value: model.supports_embedding,
        ProviderModelEnum.SUPPORTS_FINE_TUNING.value: model.supports_fine_tuning,
        ProviderModelEnum.SUPPORTS_SEARCH.value: model.supports_search,
        ProviderModelEnum.SUPPORTS_CODE_INTERPRETER.value: model.supports_code_interpreter,
        ProviderModelEnum.SUPPORTS_IMAGE_GENERATION.value: model.supports_image_generation,
        ProviderModelEnum.SUPPORTS_AUDIO_GENERATION.value: model.supports_audio_generation,
        ProviderModelEnum.SUPPORTS_TEXT_GENERATION.value: model.supports_text_generation,
        ProviderModelEnum.SUPPORTS_TRANSLATION.value: model.supports_translation,
        ProviderModelEnum.SUPPORTS_SUMMARIZATION.value: model.supports_summarization,
    }


@cache_results(timeout=CACHE_TIMEOUT)
def get_models_for_provider(provider_name: str) -> list[ProviderModelTypedDict]:
    """
    Return the settings of each of a Provider's active models, as :func:`get_model_for_provider` returns one's.

    The result is cached for :data:`CACHE_TIMEOUT` seconds.

    :param provider_name: The Provider's name, e.g. ``openai``.
    :returns: The models' settings, or an empty list if the Provider has no active model.
    :raises SmarterValueError: If no Provider has this name.
    :raises SmarterBusinessRuleViolationError: If the Provider, or the account that owns it, is not active.
    :raises SmarterConfigurationError: If the environment has no production API key for the Provider.
    """
    provider = get_provider(provider_name=provider_name)
    provider_models = ProviderModel.objects.filter(provider=provider, is_active=True)

    logger.debug("Fetched and cached models for provider_name: %s, models: %s", provider_name, list(provider_models))
    return [
        get_model_for_provider(provider_name=provider_name, model_name=provider_model.name)
        for provider_model in provider_models
    ]
