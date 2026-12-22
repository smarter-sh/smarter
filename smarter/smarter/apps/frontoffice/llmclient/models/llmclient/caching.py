"""The cached lookups of LLMClients."""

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
    from smarter.apps.frontoffice.llmclient.models.llmclient import LLMClient

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.LLM_CLIENT_LOGGING])


class LLMClientCaching(MetaDataWithOwnershipModel):
    """Finds LLMClients by their id, name or owner, in the cache first."""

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
        Retrieve a model instance using caching to optimize performance.

        Example usage:

        .. code-block:: python

            # Retrieve a LLMClient instance by primary key with caching
            llmclient = LLMClient.get_cached_object(pk=1)

            # Retrieve a LLMClient instance by name and user profile with caching
            llmclient = LLMClient.get_cached_object(name="example", user_profile=my_user_profile)

        :param pk: The primary key of the model instance to retrieve.
        :param name: The name of the model instance to retrieve.
        :param user: The user associated with the model instance.
        :param user_profile: The user profile associated with the model instance.
        :param account: The account associated with the model instance.

        :returns: The model instance if found, otherwise None.
        :rtype: Optional["LLMClient"]
        """
        logger.debug(
            "called %s with pk=%s, name=%s, user=%s, user_profile=%s, account=%s, invalidate=%s",
            cls.__name__,
            pk,
            name,
            user,
            user_profile,
            account,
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
        Retrieve a list of LLMClient instances associated with a user profile using caching.

        Example usage:

        .. code-block:: python

            # Retrieve LLMClient instances for a user profile with caching
            llmclients = LLMClient.get_cached_objects(my_user_profile, invalidate=True)

        :param invalidate: Whether to invalidate the cache for this retrieval.
        :param user_profile: The user profile for which to retrieve LLMClient instances.
        :param taggit: Unused. Accepted for the signature of the base class.
        :param kwargs: Unused. Accepted for the signature of the base class.

        :returns: A queryset of LLMClient instances associated with the user profile.
        :rtype: models.QuerySet["LLMClient"]
        """

        @cache_results()
        def _get_llmclients_for_user_profile_id(
            user_profile_id: int, class_name: str = cls.__name__
        ) -> models.QuerySet["LLMClient"]:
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
