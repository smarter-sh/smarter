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
from smarter.common.utils import rfc1034_compliant_str
from smarter.lib import logging
from smarter.lib.django import waffle
from smarter.lib.django.models import TimestampedModel
from smarter.lib.django.shortcuts import reverse
from smarter.lib.typing import SmarterDictType

from .const import VERIFICATION_LEAD_TIME, VERIFICATION_LIFETIME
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
    """Check if logging should be done based on the waffle switch."""
    return waffle.switch_is_active(waffle.SmarterWaffleSwitches.PROVIDER_LOGGING) or waffle.switch_is_active(
        waffle.SmarterWaffleSwitches.PLUGIN_LOGGING
    )


logger = logging.getSmarterLogger(__name__, condition_func=should_log)

CONNECTIVITY_TIMEOUT = 10
"""Seconds that :meth:`Provider.test_connectivity` waits for the API."""

CACHE_TIMEOUT = int(60 / 2)  # 30 seconds


class ProviderModelTypedDict(TypedDict):
    """TypedDict for provider model information."""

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
    """The verification and lifecycle status of a Provider."""

    UNVERIFIED = "unverified", "Unverified"
    VERIFYING = "verifying", "Verifying"
    FAILED = "failed", "Verification Failed"
    VERIFIED = "verified", "Verified"
    SUSPENDED = "suspended", "Suspended"
    DEPRECATED = "deprecated", "Deprecated"


class ProviderVerificationTypes(models.TextChoices):
    """The kinds of verification test that a Provider undergoes."""

    API_CONNECTIVITY = "api_connectivity", "Api Connectivity"
    LOGO = "logo", "Logo"
    CONTACT_EMAIL = "contact_email", "Contact Email"
    SUPPORT_EMAIL = "support_email", "Support Email"
    WEBSITE_URL = "website_url", "Website URL"
    TOS_URL = "tos_url", "Terms of Service URL"
    DOCS_URL = "docs_url", "Documentation URL"
    PRIVACY_POLICY_URL = "privacy_policy_url", "Privacy Policy URL"
    TOS_ACCEPTANCE = "tos_acceptance", "Terms of Service Acceptance"
    PRODUCTION_API_KEY = "production_api_key", "Production API Key"


class ProviderModelVerificationTypes(models.TextChoices):
    """The kinds of capability verification test that a Provider's model undergoes."""

    STREAMING = "streaming", "Streaming"
    TOOLS = "tools", "Tools"
    TEXT_INPUT = "text_input", "Text Input"
    IMAGE_INPUT = "image_input", "Image Input"
    AUDIO_INPUT = "audio_input", "Audio Input"
    FINE_TUNING = "fine_tuning", "Fine Tuning"
    SEARCH = "search", "Search"
    CODE_INTERPRETER = "code_interpreter", "Code Interpreter"
    TEXT_TO_IMAGE = "text_to_image", "Text to Image"
    TEXT_TO_AUDIO = "text_to_audio", "Text to Audio"
    TEXT_TO_TEXT = "text_to_text", "Text to Text"
    TRANSLATION = "translation", "Translation"
    SUMMARIZATION = "summarization", "Summarization"


class ProviderApis(models.TextChoices):
    """
    The apis that a Provider may speak, each of which Smarter translates its requests into (ADR-045).

    Each has a :class:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.api.ProviderApi`,
    found by its value in
    :data:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.api.PROVIDER_APIS`.
    """

    OPENAI_CHAT_COMPLETIONS = "openai-chat-completions", "OpenAI Chat Completions"
    ANTHROPIC_MESSAGES = "anthropic-messages", "Anthropic Messages"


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
        Indicates whether the model instance is considered a billable resource.

        This property can be overridden in subclasses to specify which models are billable.
        By default, it returns False, indicating that the base TimestampedModel is not billable.

        :returns: True if the instance is billable, False otherwise.
        :rtype: bool
        """
        return True

    @property
    def manifest_url(self) -> Optional[str]:
        """
        Returns the URL to the plugin's manifest.

        This property constructs the URL to the plugin's manifest based on its kind and RFC 1034-compliant name.
        The URL follows the pattern: ``/plugins/{kind}/{name}/manifest/``, where ``{kind}`` is the RFC 1034-compliant kind
        of the plugin, and ``{name}`` is the RFC 1034-compliant name of the plugin.

        **Example:**

        .. code-block:: python

            self.rfc1034_compliant_kind  # 'static'
            self.rfc1034_compliant_name  # 'example-plugin
            self.manifest_url  # '/plugins/static/example-plugin/manifest/'
        """
        # pylint: disable=C0415
        from .urls import ProviderReverseNames

        return reverse(
            f"{ProviderReverseNames.namespace}:{ProviderReverseNames.detailview}",
            kwargs={"hashed_id": self.hashed_id},  # type: ignore
        )

    @property
    def is_official_provider(self) -> bool:
        """Check if the provider is an official provider."""
        return self.user_profile == smarter_cached_objects.smarter_admin_user_profile

    @property
    def tos_accepted(self) -> bool:
        """Check if the terms of service have been accepted."""
        return self.tos_accepted_at is not None and self.tos_accepted_by is not None

    def production_api_key(self, mask: bool = True) -> str:
        """Return the production API key for the provider."""
        api_key_name = f"{self.name.upper()}_API_KEY"
        api_key = os.environ.get(api_key_name)
        if api_key is None:
            raise SmarterConfigurationError(
                f"Production API key for provider {self.name} was accessed but is not set in environment variables."
            )
        return api_key if not mask else "********"

    @property
    def authorization_header(self) -> SmarterDictType:
        """
        Return the headers that authenticate a request to the provider's api, in the form that its api takes.

        The key is the production api key, when the environment holds one, or else the Provider's Secret. Each api
        authenticates its own way, e.g. OpenAI's with a bearer token, so the headers come from the Provider's
        :class:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.api.ProviderApi`.

        :returns: The headers, or an empty dictionary when the Provider has no api key.
        """
        # pylint: disable=import-outside-toplevel
        from .services.text_completion.lib.harness.base.api import (
            build_provider_api,
        )

        api_key: Optional[str] = None
        try:
            api_key = self.production_api_key(mask=False)
        except SmarterConfigurationError:
            if self.api_key:
                api_key = self.api_key.get_secret()
        if not api_key:
            return {}
        provider_api = build_provider_api(self.api, self.base_url, api_key)
        headers: SmarterDictType = dict(provider_api.auth_headers())
        return headers

    @property
    def can_activate(self) -> bool:
        """Check if the provider can be activated."""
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
        Returns a URL-friendly name for the llmclient.

        This property returns an RFC 1034-compliant name for the llmclient, suitable for use in URLs and DNS labels.

        **Example:**

        .. code-block:: python

            self.name = 'Example LLMClient 1'
            self.rfc1034_compliant_name  # 'example-llmclient-1'

        :return: The RFC 1034-compliant name, or None if ``self.name`` is not set.
        :rtype: Optional[str]
        """
        if self.name:
            return rfc1034_compliant_str(self.name)
        return None

    def test_connectivity(self) -> bool:
        """
        Test connectivity to the provider's API, and its API key, with a GET of :attr:`connectivity_test_path`.

        The request goes through :func:`~smarter.apps.backoffice.provider.egress.provider_http_client`, so a custom Provider's
        host is called through the tool worker (ADR-038).

        :returns: True if the API answers 200; False otherwise, including on a network error.
        """
        # pylint: disable=import-outside-toplevel
        from .egress import provider_http_client

        if not self.base_url:
            raise SmarterValueError("base_url is not set for this provider.")
        url = urllib.parse.urljoin(self.base_url, self.connectivity_test_path)
        headers: SmarterDictType = {}
        if self.api_key is not None:
            logger.info(
                "verifying API connectivity and key for %s with URL: %s",
                self.name,
                url,
            )
            headers = self.authorization_header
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
        Request a batch of acceptance tests.

        Set the status but don't change the is_verified flag.
        This is used to indicate that the provider is being verified but has not yet been activated.
        """
        self.status = ProviderStatus.VERIFYING
        self.save()
        provider_verification_requested.send(
            sender=self.__class__,
            instance=self,
        )

    def activate(self):
        """Activate the provider."""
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
        """Deactivate the provider."""
        self.is_active = False
        self.save()
        provider_deactivated.send(
            sender=self.__class__,
            instance=self,
        )

    def suspend(self):
        """Suspend the provider."""
        self.status = ProviderStatus.SUSPENDED
        self.is_suspended = True
        self.save()
        self.deactivate()
        provider_suspended.send(
            sender=self.__class__,
            instance=self,
        )

    def unsuspend(self):
        """Unsuspend the provider."""
        self.reset()
        provider_unsuspended.send(
            sender=self.__class__,
            instance=self,
        )

    def deprecate(self):
        """Deprecate the provider."""
        self.status = ProviderStatus.DEPRECATED
        self.is_deprecated = True
        self.save()
        self.deactivate()
        provider_deprecated.send(
            sender=self.__class__,
            instance=self,
        )

    def undeprecate(self):
        """Undeprecate the provider."""
        self.reset()
        provider_undeprecated.send(
            sender=self.__class__,
            instance=self,
        )

    def flag(self):
        """Flag the provider."""
        self.is_flagged = True
        self.save()
        self.deactivate()
        provider_flagged.send(
            sender=self.__class__,
            instance=self,
        )

    def unflag(self):
        """Unflag the provider."""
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
        """Reset the provider to its initial state."""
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
        Return a single instance of Provider by name for the given user.

        This method caches the results to improve performance.

        :param user: The user whose provider should be retrieved.
        :type user: User
        :param name: The name of the provider to retrieve.
        :type name: str
        :return: A Provider instance if found, otherwise None.
        :rtype: Optional[Provider]
        """

        account = get_cached_account_for_user(invalidate=invalidate, user=user)
        if not account:
            return None
        return cls.get_cached_provider_by_account_id_and_name(invalidate=invalidate, account_id=account.id, name=name)  # type: ignore

    def validate(self) -> None:
        """Validate the provider before saving."""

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
    #: :mod:`smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.compaction`.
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
        Check if the verification is valid: it succeeded, less than ``VERIFICATION_LIFETIME`` seconds ago.

        A verification saved within the last second has an ``elapsed_updated`` of 0, which is valid.
        """
        if self.elapsed_updated is None:
            return False
        return self.is_successful and self.elapsed_updated < VERIFICATION_LIFETIME

    @property
    def next_verification(self) -> Optional[datetime.datetime]:
        """Get the next verification time, or None for a verification that has not been saved yet."""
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
        Check if the verification is valid: it succeeded, less than ``VERIFICATION_LIFETIME`` seconds ago.

        A verification saved within the last second has an ``elapsed_updated`` of 0, which is valid.
        """
        if self.elapsed_updated is None:
            return False
        return self.is_successful and self.elapsed_updated < VERIFICATION_LIFETIME

    @property
    def next_verification(self) -> Optional[datetime.datetime]:
        """Get the next verification time, or None for a verification that has not been saved yet."""
        if self.updated_at is None:
            return None
        return self.updated_at + datetime.timedelta(seconds=VERIFICATION_LIFETIME - VERIFICATION_LEAD_TIME)

    def __str__(self) -> str:
        """String representation of the verification."""
        return f"{self.provider_model.name} - {self.verification_type}: {'Success' if self.is_successful else 'Failed'}"


@cache_results(timeout=CACHE_TIMEOUT)
def get_provider(provider_name: str) -> Provider:
    """
    Get the provider by name and account number.

    This is the primary way to
    retrieve a provider. Raises a Smarter error if anything goes wrong.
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
    Return the active Provider with this name that the user may read, or None.

    Prompts and guardrails look up their Provider on every request, so the result is
    cached, briefly, as the module's other Provider lookups are.

    .. code-block:: python

        provider = get_cached_active_provider_for_user("openai", request.user.username)

    :param provider_name: The Provider's name.
    :type provider_name: str
    :param username: The username of the user who reads the Provider.
    :type username: str
    :returns: The Provider, or None if there is no such active Provider that the user may read.
    :rtype: Optional[Provider]
    """
    try:
        user = get_cached_user_for_username(username=username)
    except User.DoesNotExist:
        return None
    provider = Provider.objects.filter(is_active=True, name=provider_name).with_read_permission_for(user).first()  # type: ignore[attr-defined]
    logger.debug(
        "Fetched and cached provider %s for provider_name: %s, username: %s", provider, provider_name, username
    )
    return provider


@cache_results(timeout=CACHE_TIMEOUT)
def get_providers() -> list[Provider]:
    """
    Get all active providers.

    This is the primary way to retrieve all providers.
    Raises a Smarter error if anything goes wrong.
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
    Get the model for a provider by name and account number.

    This is the
    primary way to retrieve a model for a provider. Raises a Smarter error if
    anything goes wrong.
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
    Get all models for a provider by name and account number.

    This is the
    primary way to retrieve all models for a provider. Raises a Smarter error if
    anything goes wrong.
    """
    provider = get_provider(provider_name=provider_name)
    provider_models = ProviderModel.objects.filter(provider=provider, is_active=True)

    logger.debug("Fetched and cached models for provider_name: %s, models: %s", provider_name, list(provider_models))
    return [
        get_model_for_provider(provider_name=provider_name, model_name=provider_model.name)
        for provider_model in provider_models
    ]
