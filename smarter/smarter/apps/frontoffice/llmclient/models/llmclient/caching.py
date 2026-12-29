"""The part of the LLMClient model that looks up LLMClients in the cache."""

from typing import TYPE_CHECKING, Optional

from cache_results import cache_results
from django.db import models

from smarter.apps.core.account.models import (
    Account,
    MetaDataWithOwnershipModel,
    User,
    UserProfile,
)
from smarter.lib import logging
from smarter.lib.django.waffle.switches import SmarterWaffleSwitches

if TYPE_CHECKING:
    from . import LLMClient

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.LLM_CLIENT_LOGGING])


class LLMClientCaching(MetaDataWithOwnershipModel):
    """Cached lookups of a single LLMClient, and of all LLMClients that a user may read."""

    # pylint: disable=C0115
    class Meta:
        abstract = True

    @classmethod
    def get_cached_object(
        cls,
        *args,
        invalidate: Optional[bool] = False,
        pk: Optional[int] = None,
        name: Optional[str] = None,
        user: Optional[User] = None,
        user_profile: Optional[UserProfile] = None,
        account: Optional[Account] = None,
        **kwargs,
    ) -> "LLMClient":
        """
        Return one LLMClient from the cache, or from the database if it isn't cached.

        The parameters are used in the order that the method of
        :class:`~smarter.apps.core.account.models.metadata_with_ownership.MetaDataWithOwnershipModel` describes. Unlike
        that method, this one never returns None.

        .. code-block:: python

            llmclient = LLMClient.get_cached_object(pk=1)
            llmclient = LLMClient.get_cached_object(name="example", user_profile=user_profile)

        :param args: Passed to the base class's method.
        :param invalidate: Whether to clear the cached entry first.
        :param pk: The primary key.
        :param name: The name, which is used if there is no ``pk``.
        :param user: The owner, for a lookup by name.
        :param user_profile: The owner's profile, for a lookup by name.
        :param account: The owner's account, for a lookup by name.
        :param kwargs: Passed to the base class's method.
        :returns: The LLMClient.
        :raises LLMClient.DoesNotExist: If there is no such LLMClient.
        """
        logger.debug(
            "called %s with pk=%s, name=%s, user_id=%s, user_profile_id=%s, account_id=%s, invalidate=%s",
            cls.__name__,
            pk,
            name,
            getattr(user, "pk", None),
            getattr(user_profile, "pk", None),
            getattr(account, "pk", None),
            invalidate,
        )

        retval = super().get_cached_object(*args, invalidate=invalidate, pk=pk, name=name, user=user, user_profile=user_profile, account=account, **kwargs)  # type: ignore[assignment]
        if retval is None:
            raise cls.DoesNotExist(f"{cls.__name__} matching query does not exist.")
        return retval  # type: ignore[return-value]

    @classmethod
    def get_cached_objects(
        cls, invalidate: Optional[bool] = False, user_profile: Optional[UserProfile] = None, taggit=True, **kwargs
    ) -> models.QuerySet["LLMClient"]:
        """
        Return the LLMClients that a user may read, from the cache if available.

        Unlike the base class's method, it includes the LLMClients that other users share with this one.

        .. code-block:: python

            llmclients = LLMClient.get_cached_objects(user_profile=user_profile, invalidate=True)

        :param invalidate: Whether to clear the cached list first.
        :param user_profile: The user's profile. Without it, the LLMClients of every owner are returned.
        :param taggit: Unused. Accepted for compatibility with the base class.
        :param kwargs: Unused. Accepted for compatibility with the base class.
        :returns: The LLMClients, with their tags and owners loaded.
        """

        @cache_results()
        def _get_llmclients_for_user_profile_id(
            user_profile_id: int, class_name: str = cls.__name__
        ) -> models.QuerySet["LLMClient"]:
            """
            Read the LLMClients that the user may read from the database.

            The result is cached.

            :param user_profile_id: The id of the user's profile, which is the cache key.
            :param class_name: The class's name, which is part of the cache key.
            :returns: The LLMClients, with their tags and owners.
            """
            logger.debug("called with user_profile=%s, invalidate=%s", user_profile, invalidate)
            retval = (
                cls.objects.with_read_permission_for(user=user_profile.user)  # type: ignore
                .prefetch_related("tags")
                .select_related("user_profile", "user_profile__account", "user_profile__user")
            )
            logger.debug(
                "fetched and cached %s llmclients for user_profile_id: %s",
                len(retval),
                user_profile_id,
            )
            return retval

        if invalidate and user_profile:
            _get_llmclients_for_user_profile_id.invalidate(user_profile_id=user_profile.id, class_name=cls.__name__)  # type: ignore[union-attr]

        if user_profile:
            return _get_llmclients_for_user_profile_id(user_profile_id=user_profile.id, class_name=cls.__name__)  # type: ignore[return-value]

        return super().get_cached_objects(user_profile=user_profile, invalidate=invalidate)  # type: ignore[return-value]


__all__ = ["LLMClientCaching"]
