"""The LLMClientAPIKey model, which attaches an API key to an LLMClient."""

from typing import Optional

from cache_results import cache_results
from django.db import models
from django.utils import timezone

from smarter.apps.core.account.models import User, get_resolved_user
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.apps.core.platform.api.token_authentication import (
    RequestType,
    authenticated_api_key,
)
from smarter.lib import logging
from smarter.lib.django.models import TimestampedModel
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .llmclient import LLMClient

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.LLM_CLIENT_LOGGING])


class LLMClientAPIKey(TimestampedModel):
    """
    An API key that is attached to an LLMClient, whose callers must then authenticate with it.

    An LLMClient to which an active API key is attached accepts only that key, and its owner's own login to the web
    console. It refuses every other key, including the owner's others. See :meth:`accepts_request`.

    .. important::

        A deployed LLMClient without an active API key is public: it answers anonymous requests.

    The key is a :class:`~smarter.apps.core.drf.models.SmarterAuthToken`, which its owner activates and deactivates. An
    inactive key has no effect. The manifest names the key in ``spec.apiKey``.

    .. code-block:: python

        LLMClientAPIKey.attach(llmclient, api_key)
        LLMClientAPIKey.has_active_api_key(llmclient)  # True
        LLMClientAPIKey.detach(llmclient)
    """

    class Meta:
        verbose_name_plural = "LLMClient API Keys"

    #: The LLMClient that the API key protects.
    llmclient = models.ForeignKey(LLMClient, on_delete=models.CASCADE)

    #: The API key.
    api_key = models.ForeignKey(SmarterAuthToken, on_delete=models.CASCADE)

    @classmethod
    def has_active_api_key(cls, llmclient: LLMClient, invalidate: Optional[bool] = False) -> bool:
        """
        Return whether an active API key is attached to an LLMClient.

        The result is cached for ``cache_expiration`` seconds.

        :param llmclient: The LLMClient, or None.
        :param invalidate: Whether to clear the cached result first.
        :returns: True if there is an active key, False if there is none, or no LLMClient.
        """

        @cache_results(cls.cache_expiration)
        def _has_active_api_key(llmclient_id: int, class_name: str) -> bool:
            """
            Search the database for an active API key.

            The result is cached.

            :param llmclient_id: The id of the LLMClient.
            :param class_name: The class's name, which is part of the cache key.
            :returns: True if one is attached to the LLMClient.
            """
            logger.debug("querying and caching results for llmclient=%s", llmclient)
            return cls.objects.filter(llmclient_id=llmclient_id, api_key__is_active=True).exists()

        if invalidate and llmclient:
            _has_active_api_key.invalidate(llmclient_id=llmclient.id, class_name=LLMClientAPIKey.__name__)  # type: ignore[union-attr]

        if llmclient:
            return _has_active_api_key(llmclient_id=llmclient.id, class_name=LLMClientAPIKey.__name__)  # type: ignore[return-value]
        return False

    @classmethod
    def accepts_request(cls, llmclient: LLMClient, request: RequestType) -> bool:
        """
        Return whether the credentials of a request give access to an LLMClient, as far as its API keys are concerned.

        An LLMClient without an active API key accepts every request. One with an active key accepts:

        - a request that is authenticated with an attached key;
        - a request that is authenticated by a session, such as the web console's, if its user is the LLMClient's owner.

        A key identifies its user too, but the user's other keys are refused, so that a key that is published in a web
        page gives access to its own LLMClient only.

        **Side effects:** one or two database queries. The result isn't cached, because this is a security check.

        :param llmclient: The LLMClient.
        :param request: The request, a Django request or Django REST Framework's.
        :returns: True if the LLMClient accepts the request.
        """
        attachments = cls.objects.filter(llmclient=llmclient, api_key__is_active=True)
        attached_keys = set(attachments.values_list("api_key_id", flat=True))
        if not attached_keys:
            return True
        api_key = authenticated_api_key(request)
        if api_key is not None:
            return api_key.pk in attached_keys
        user = get_resolved_user(request.user) if request.user else None  # type: ignore[union-attr]
        if not isinstance(user, User):
            return False
        return user.pk == llmclient.user_profile.user_id  # type: ignore[attr-defined]

    # pylint: disable=W0221
    @classmethod
    def get_cached_objects(
        cls, invalidate: Optional[bool] = False, llmclient: Optional[LLMClient] = None, **kwargs
    ) -> models.QuerySet["LLMClientAPIKey"]:
        """
        Return the API keys that are attached to an LLMClient, from the cache if available.

        .. code-block:: python

            attachments = LLMClientAPIKey.get_cached_objects(llmclient=llmclient, invalidate=True)

        :param invalidate: Whether to clear the cached list first.
        :param llmclient: The LLMClient. Without it, the rows of every LLMClient are returned.
        :param kwargs: Unused. Accepted for compatibility with the base class.
        :returns: The attachments, with their LLMClients, keys and owners loaded. The queryset is empty if none of the
            LLMClient's keys is active.
        """

        @cache_results(cls.cache_expiration)
        def _get_api_keys_for_llmclient_id(
            llmclient_id: int, class_name: str = cls.__name__
        ) -> models.QuerySet["LLMClientAPIKey"]:
            """
            Read the API keys of an LLMClient from the database.

            The result is cached.

            :param llmclient_id: The id of the LLMClient.
            :param class_name: The class's name, which is part of the cache key.
            :returns: The rows, with their LLMClients, API keys and owners.
            """
            logger.debug("querying and caching results for llmclient=%s, ", llmclient)
            return cls.objects.filter(llmclient_id=llmclient_id).select_related(
                "llmclient",
                "llmclient__user_profile",
                "llmclient__user_profile__user",
                "llmclient__user_profile__account",
                "api_key",
                "api_key__user_profile",
                "api_key__user_profile",
                "api_key__user_profile__user",
                "api_key__user_profile__account",
            )

        if invalidate and llmclient:
            _get_api_keys_for_llmclient_id.invalidate(llmclient_id=llmclient.id, class_name=cls.__name__)  # type: ignore[union-attr]

        if llmclient:
            if LLMClientAPIKey.has_active_api_key(llmclient=llmclient, invalidate=invalidate):
                return _get_api_keys_for_llmclient_id(llmclient_id=llmclient.id, class_name=cls.__name__)  # type: ignore[return-value]
            return LLMClientAPIKey.objects.none()

        return super().get_cached_objects(invalidate=invalidate)  # type: ignore[return-value]

    @classmethod
    def attach(cls, llmclient: LLMClient, api_key: SmarterAuthToken) -> "LLMClientAPIKey":
        """
        Attach an API key to an LLMClient, and detach any other, as applying ``spec.apiKey`` does.

        The LLMClient's cached API keys are cleared, so that it requires authentication immediately. Its ``updated_at``
        is updated, so that its cached manifest, which names the key, is rebuilt.

        :param llmclient: The LLMClient.
        :param api_key: The API key, which must belong to the LLMClient's account. The method doesn't check this.
        :returns: The new or existing attachment.
        """
        cls.objects.filter(llmclient=llmclient).exclude(api_key=api_key).delete()
        attachment, created = cls.objects.get_or_create(llmclient=llmclient, api_key=api_key)
        cls.attachments_changed(llmclient)
        logger.debug(
            "%s api key %s to llmclient %s",
            "attached" if created else "kept",
            api_key.name,
            llmclient.name,
        )
        return attachment

    @classmethod
    def detach(cls, llmclient: LLMClient) -> int:
        """
        Detach every API key from an LLMClient, which is then public if it is deployed.

        :param llmclient: The LLMClient.
        :returns: The number of API keys that were detached.
        """
        count, _ = cls.objects.filter(llmclient=llmclient).delete()
        cls.attachments_changed(llmclient)
        logger.debug(
            "detached %s api keys from llmclient %s",
            count,
            llmclient.name,
        )
        return count

    @classmethod
    def attachments_changed(cls, llmclient: LLMClient) -> None:
        """
        Clear the caches that depend on an LLMClient's API keys, and update its ``updated_at``.

        :param llmclient: The LLMClient whose keys changed.
        """
        cls.get_cached_objects(invalidate=True, llmclient=llmclient)
        LLMClient.objects.filter(pk=llmclient.pk).update(updated_at=timezone.now())
        LLMClient.get_cached_object(pk=llmclient.pk, invalidate=True)


__all__ = [
    "LLMClientAPIKey",
]
