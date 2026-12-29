# pylint: disable=W0613,C0115
"""
The ``Provider`` model: an LLM vendor's api that Smarter sends prompts to.

- :class:`Provider` is the model, with the methods that verify, activate, suspend, deprecate and flag a Provider, and
  that authenticate a request to its api.
- :class:`ProviderStatus` is where a Provider stands in its verification.
- :class:`ProviderApis` lists the apis that a Provider may speak (ADR-045).

A Provider's models are in :mod:`smarter.apps.backoffice.provider.models.provider_model`, and its checks in
:mod:`smarter.apps.backoffice.provider.models.provider_verification`.
"""

import os
import urllib.parse
from collections.abc import Sequence
from typing import Optional

import httpx
from cache_results import cache_results
from django.conf import settings
from django.db import models

from smarter.apps.backoffice.provider.const import ANTHROPIC_API_HOST, ANTHROPIC_VERSION
from smarter.apps.backoffice.provider.signals import (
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
from smarter.apps.core.account.caching import (
    get_cached_account_for_user,
    smarter_cached_objects,
)
from smarter.apps.core.account.models import (
    MetaDataWithOwnershipModel,
    MetaDataWithOwnershipModelManager,
    User,
    UserProfile,
)
from smarter.apps.core.secret.models import Secret
from smarter.common.exceptions import SmarterConfigurationError, SmarterValueError
from smarter.common.utils import rfc1034_compliant_str
from smarter.lib import logging
from smarter.lib.django.shortcuts import reverse
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.PROVIDER_LOGGING, SmarterWaffleSwitches.PLUGIN_LOGGING]
)

CONNECTIVITY_TIMEOUT = 10
"""Seconds that :meth:`Provider.test_connectivity` waits for the API."""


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
        from smarter.apps.backoffice.provider.urls import ProviderReverseNames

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
        from smarter.apps.backoffice.provider.services.text_completion.apis.base import (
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
        from smarter.apps.backoffice.provider.egress import provider_http_client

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
            """
            Read a Provider from the database.

            The result is cached, None included.

            :param account_id: The id of the account that owns it.
            :param name: The Provider's name.
            :returns: The Provider, or None if the account has none by that name.
            """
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
            """
            Read the Providers that the user may read.

            The result is cached.

            :param user_id: The user's id, which is the cache key.
            :returns: The Providers.
            """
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


__all__ = ["CONNECTIVITY_TIMEOUT", "Provider", "ProviderApis", "ProviderStatus"]
