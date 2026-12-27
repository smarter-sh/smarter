"""
The base class of everything that a user creates on Smarter: what the parts of this package add up to.

:class:`MetaDataWithOwnershipModel` is the class that a model extends. It inherits the owner and the sharing from
:class:`~smarter.apps.core.account.models.metadata_with_ownership.sharing.OwnedResourceSharing`, and the cached lookups
from :class:`~smarter.apps.core.account.models.metadata_with_ownership.lookups.OwnedResourceLookups`. This module adds
what changes or uses a resource: saving it, copying it, and checking its budgets before it spends.
"""

from functools import cached_property
from typing import Optional

from django.db import models

from smarter.apps.core.account.models.budget import charge_authorization
from smarter.apps.core.account.models.user_profile import UserProfile
from smarter.common.exceptions import SmarterValueError
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .lookups import OwnedResourceLookups

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ACCOUNT_LOGGING])


class MetaDataWithOwnershipModel(OwnedResourceLookups):
    """
    The abstract base of everything that a user creates on Smarter, and therefore owns.

    Smarter calls these things resources. An LLMClient, a Provider, a Guardrail, a Connection, a Secret, a
    CustomDomain and an API key are all resources. Whatever a resource does, the same three questions arise about it,
    and this class answers them once for all of the models that extend it:

    - **Whose is it?** ``user_profile`` is its owner.
    - **Who else may see it?** ``sharing`` says whether it is private or shared.
    - **May it spend money?** :meth:`authorize` checks its budgets.

    **The owner is a UserProfile, not a User**

    A :class:`~smarter.apps.core.account.models.UserProfile` is one person's place in one account, so a resource
    belongs to a person and to an account at once. For example, an instructor who teaches two class sections owns the
    LLMClient of the morning section through one UserProfile, and that of the evening section through another. Neither
    class sees the other's.

    Because the name of a resource is unique per owner, two users can each have an LLMClient named
    ``homework_helper``. Deleting a UserProfile deletes every resource that it owns.

    **Private and shared**

    A private resource is visible to its owner, and to superusers. The administrators of its account can't see it. A
    shared resource can be read by the other users of its account, and by the accounts with which the account shares
    (see :class:`~smarter.apps.core.account.models.Account`). For example, an IT department shares its database
    Connection with the company, and keeps an experiment private.

    A new resource is private, except in the Smarter account, whose resources are shared with every account. A model
    whose rows must never be shared, such as an API key, sets ``sharing`` to None.

    **Fields**

    - ``user_profile``: the owner.
    - ``sharing``: ``private`` or ``shared``. See
      :class:`~smarter.apps.core.account.models.metadata_with_ownership.sharing.OwnedResourceSharing.SharingChoices`.
    - The ``name``, ``description``, ``version``, tags and annotations are those of
      :class:`~smarter.apps.core.platform.models.MetaDataModel`.

    **Methods to start with**

    - ``objects.with_read_permission_for(user)`` and ``objects.with_ownership_permission_for(user)`` return the
      resources that a user may read, and those that the user may manage. Begin every query on behalf of a user with
      one of them.
    - :meth:`~smarter.apps.core.account.models.metadata_with_ownership.lookups.OwnedResourceLookups.get_cached_object`
      and
      :meth:`~smarter.apps.core.account.models.metadata_with_ownership.lookups.OwnedResourceLookups.get_cached_objects`
      find resources by their name and owner, from the cache. They don't check a user's permissions.
    - :meth:`~smarter.apps.core.account.models.metadata_with_ownership.sharing.OwnedResourceSharing.is_visible_to`
      checks one resource that was found in another way.
    - :meth:`authorize` raises ``SmarterBudgetExceededError`` if a budget forbids further spending. Call it before
      every charge.

    **Example**

    .. code-block:: python

        # every Guardrail that a student may use: their own, and those that are shared with them.
        Guardrail.objects.with_read_permission_for(student)

    The class is abstract, and has no table of its own.
    """

    # pylint: disable=missing-class-docstring
    class Meta:
        abstract = True
        constraints = [
            models.UniqueConstraint(fields=["user_profile", "name"], name="%(app_label)s_%(class)s_unique"),
        ]

    def authorize(self) -> None:
        """
        Check that no budget forbids charges to this resource.

        Call it before spending on the resource. Looking a resource up, or checking that it is ready, doesn't call it,
        so a resource whose budget is exceeded can still be viewed and managed. It does nothing for a kind that is never
        charged.

        :raises SmarterBudgetExceededError: If a budget's lock forbids charges to the resource.
        """
        if not self.is_billable_resource:
            return None
        charge_authorization(self.record_locator, self.__class__.__name__)  # type: ignore

    @cached_property
    def ready(self) -> bool:
        """
        Return whether the resource is saved and has an owner.

        A kind that needs more, such as a deployment, overrides it. The answer is kept for the life of the instance.

        :returns: True if the resource can be used.
        """
        retval = super().ready and self.user_profile is not None
        return retval

    @classmethod
    def has_concrete_parent(cls) -> bool:
        """
        Return whether the model extends another model that has a table, as a proxy model or ``SqlConnection`` does.

        Abstract parents don't count, because they are only parts of the model, as ``LLMClient``'s are.

        :returns: True if one of the model's parents isn't abstract.
        """
        # cls.__mro__ lists the class itself, then every class that it extends. [1:] skips the class itself.
        for parent in cls.__mro__[1:]:
            options = getattr(parent, "_meta", None)
            if options is not None and not options.abstract:
                return True
        return False

    def save(self, *args, **kwargs):
        """
        Save the resource, and replace its cached copies.

        A new resource without a ``sharing`` gets
        :meth:`~smarter.apps.core.account.models.metadata_with_ownership.sharing.OwnedResourceSharing.default_sharing`.

        After a change to an existing resource, the copies that
        :meth:`~smarter.apps.core.account.models.metadata_with_ownership.lookups.OwnedResourceLookups.get_cached_object`
        and
        :meth:`get_cached_objects
        <smarter.apps.core.account.models.metadata_with_ownership.lookups.OwnedResourceLookups.get_cached_objects>`
        hold are cleared and read again. A lookup that fails is ignored, because its old copy is already gone: a lookup
        by name and account fails, for example, when another member of the account owns a resource with the same name. A
        model that has a concrete parent (:meth:`has_concrete_parent`) skips this step.

        :param args: Passed to Django's ``save()``.
        :param kwargs: Passed to Django's ``save()``.
        """
        is_new = self.pk is None
        if is_new and self.sharing == "":
            self.sharing = self.default_sharing(self.user_profile)
        super().save(*args, **kwargs)
        if not is_new and not self.has_concrete_parent():
            self.__class__.get_cached_object(pk=self.pk, class_name=self.__class__.__name__, invalidate=True)
            try:
                self.__class__.get_cached_object(
                    name=self.name, user_profile=self.user_profile, class_name=self.__class__.__name__, invalidate=True
                )
            except self.__class__.DoesNotExist:
                pass
            try:
                self.__class__.get_cached_object(
                    name=self.name,
                    account=self.user_profile.account,
                    class_name=self.__class__.__name__,
                    invalidate=True,
                )
            except self.__class__.DoesNotExist:
                pass
            except SmarterValueError:
                # names are unique per user profile, not per account, so the lookup by name and account
                # finds several rows when other users of the account own a resource with this name.
                pass
            try:
                self.__class__.get_cached_objects(invalidate=True, user_profile=self.user_profile)
            except self.__class__.DoesNotExist:
                pass

    def clone(
        self,
        new_name: Optional[str] = None,
        new_version: Optional[str] = None,
        user_profile: Optional[UserProfile] = None,
    ) -> "MetaDataWithOwnershipModel":
        """
        Save a copy of this resource, with a new name, version or owner.

        The copy's ``sharing`` is not taken from this resource: it is that of any new resource of its owner
        (:meth:`default_sharing
        <smarter.apps.core.account.models.metadata_with_ownership.sharing.OwnedResourceSharing.default_sharing>`),
        so a copy of a shared resource is usually private. The method copies the model's own fields. Its tags, and rows
        of other models that refer to it, aren't copied unless a subclass does so.

        :param new_name: The copy's name. Defaults to this name and " (clone)", with a number if the owner already has
            that one.
        :param new_version: The copy's version. Defaults to this version.
        :param user_profile: The copy's owner. Defaults to this owner.
        :returns: The copy.
        """
        logger.debug(
            "called with new_name: %s, new_version: %s, user_profile: %s",
            new_name,
            new_version,
            user_profile,
        )
        user_profile = user_profile or self.user_profile
        if not new_name:
            new_name = f"{self.name} (clone)"
            i = 0
            while True:
                try:
                    self.__class__.objects.get(name=new_name, user_profile=user_profile)
                    i += 1
                    new_name = f"{self.name} (clone {i})"
                except self.__class__.DoesNotExist:
                    break

        clone_kwargs = {
            "name": new_name,
            "version": new_version or self.version,
            "user_profile": user_profile,
        }
        clone_kwargs.update(
            {
                field.name: getattr(self, field.name)
                for field in self._meta.fields
                if field.name not in clone_kwargs
                and field.name not in ("id", "pk", "created_at", "updated_at", "sharing")
                and not field.auto_created
            }
        )
        retval = self.__class__.objects.create(**clone_kwargs)
        logger.debug(
            "created new instance: %s",
            retval,
        )
        return retval

    def __str__(self) -> str:
        """
        Return the primary key, the name and the owner of the resource.

        :returns: The text, in the format ``<pk> <name> (owned by <user profile>)``.
        """
        return f"{self.pk} {self.name} (owned by {self.user_profile})"

    def __repr__(self) -> str:
        """
        Return a representation for debugging, with the class, primary key, name, version and owner.

        :returns: The representation.
        """
        return f"<{self.__class__.__name__} pk={self.pk} name={self.name} version={self.version} user_profile={self.user_profile}>"


__all__ = [
    "MetaDataWithOwnershipModel",
]
