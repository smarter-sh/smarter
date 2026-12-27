"""
Ownership and sharing: whose a resource is, and whether anybody else may see it.

Jane works on a chatbot by herself, and shares it with her colleagues when it is ready. :class:`OwnedResourceSharing`
has the two fields that record this, ``user_profile`` and ``sharing``, and the methods that remove private resources
from what other users see.

The querysets in :mod:`~smarter.apps.core.account.models.metadata_with_ownership.querysets` decide which accounts'
resources a user may read, and then call these methods. A kind with more rules overrides them, as ``LLMClient`` does.
"""

from typing import Any, Optional

from django.contrib.auth.models import User
from django.db import models

from smarter.apps.core.account.models.user_profile import UserProfile
from smarter.apps.core.platform.models import MetaDataModel
from smarter.common.const import SMARTER_ACCOUNT_NUMBER

from .managers import MetaDataWithOwnershipModelManager
from .querysets import SmarterQuerySetWithPermissions


class OwnedResourceSharing(MetaDataModel):
    """
    The part of an owned resource that says whose it is, and who else may see it.

    Every LLMClient, Secret and Connection has an owner, and is either private or shared with the owner's colleagues.
    This class stores both, and applies them:

    - ``user_profile`` is the owner: a person, in one of their accounts.
    - ``sharing`` is a :class:`SharingChoices`. :meth:`default_sharing` chooses it for a new resource.
    - :meth:`restrict_readable` and :meth:`restrict_manageable` remove other users' private resources from a query. A
      kind overrides them to add rules of its own.
    - :meth:`is_visible_to` applies the same rules to one resource.

    The class is abstract. A model extends
    :class:`~smarter.apps.core.account.models.metadata_with_ownership.MetaDataWithOwnershipModel`, which includes it.
    """

    # pylint: disable=missing-class-docstring
    class Meta:
        abstract = True

    objects: MetaDataWithOwnershipModelManager = MetaDataWithOwnershipModelManager()

    class SharingChoices(models.TextChoices):
        """
        Whether a resource is its owner's alone, or available to their colleagues.

        A user keeps a chatbot private while they work on it, and shares it when the team may use it. The owner sets it
        in the web console, or with ``sharing`` in the resource's manifest. The values are those of
        :data:`~smarter.lib.manifest.enum.SAMSharing`.

        - ``private``: only the owner and superusers may see it. The account's administrators may not.
        - ``shared``: every member of the owner's account may read and use it, and so may the members of the accounts
          that the account shares its resources with. Only the owner and the account's administrators may change it.
        """

        PRIVATE = "private", "Private"
        SHARED = "shared", "Shared"

    user_profile = models.ForeignKey(UserProfile, on_delete=models.CASCADE)

    #: Who may see the resource: its owner only, or also the members of the owner's account, and of the
    #: accounts that it shares its resources with. It is empty only until a new resource is saved, which
    #: sets :meth:`default_sharing`. A model whose rows can't be shared, e.g. Prompt, sets it to None,
    #: which removes the field.
    #: Example: "shared"
    sharing = models.CharField(max_length=16, choices=SharingChoices, default="", blank=True)

    @classmethod
    def default_sharing(cls, user_profile: UserProfile) -> str:
        """
        Return the sharing of a new resource that doesn't specify one.

        :param user_profile: The new resource's owner.
        :returns: ``shared`` in the Smarter account, whose resources are meant for every account, and ``private`` in any
            other.
        """
        if user_profile.account.account_number == SMARTER_ACCOUNT_NUMBER:
            return cls.SharingChoices.SHARED
        return cls.SharingChoices.PRIVATE

    @classmethod
    def exclude_private(
        cls, queryset: "SmarterQuerySetWithPermissions[Any]", user: User
    ) -> "SmarterQuerySetWithPermissions[Any]":
        """
        Remove other users' private resources from a queryset, unless the user is a superuser.

        :param queryset: Resources of this model.
        :param user: The user.
        :returns: The user's own resources, and the shared ones. Nothing is removed for a superuser, or for a model that
            can't be shared, i.e. one that sets ``sharing`` to None.
        """
        if cls.sharing is None:
            return queryset
        if user.is_superuser:
            return queryset
        is_shared = models.Q(sharing=cls.SharingChoices.SHARED)
        is_own = models.Q(user_profile__user=user)
        return queryset.filter(is_shared | is_own)

    @classmethod
    def restrict_readable(
        cls, queryset: "SmarterQuerySetWithPermissions[Any]", user: User
    ) -> "SmarterQuerySetWithPermissions[Any]":
        """
        Remove the resources that this model hides from a user who could otherwise read them.

        Here, those are other users' private resources. A kind with more rules overrides the method, e.g.
        ``LLMClient``, which also hides an LLMClient that only the platform's staff may use.

        :meth:`with_read_permission_for
        <smarter.apps.core.account.models.metadata_with_ownership.SmarterQuerySetWithPermissions.with_read_permission_for>`
        calls it last. Code that finds resources by their account, rather than by a user's permissions, must call it
        itself.

        :param queryset: The resources of the accounts that the user may read.
        :param user: The user.
        :returns: The resources that the user may read.
        """
        return cls.exclude_private(queryset, user)

    @classmethod
    def restrict_manageable(
        cls, queryset: "SmarterQuerySetWithPermissions[Any]", user: User
    ) -> "SmarterQuerySetWithPermissions[Any]":
        """
        Remove the private resources of an account's members from what the account's administrators may manage.

        :meth:`with_ownership_permission_for
        <smarter.apps.core.account.models.metadata_with_ownership.SmarterQuerySetWithPermissions.with_ownership_permission_for>`
        calls it last.

        :param queryset: The resources that the user owns or administers.
        :param user: The user.
        :returns: The resources that the user may manage.
        """
        return cls.exclude_private(queryset, user)

    def is_visible_to(self, user: Optional[object]) -> bool:
        """
        Return whether this resource may be shown to a user, once their account is known to be allowed to read it.

        It applies :meth:`restrict_readable` to one resource. The caller must already have checked the account. Unless
        the resource is the user's own, it queries the database.

        :param user: The user, or an anonymous user.
        :returns: False for another user's private resource, unless the user is a superuser. An anonymous user may see a
            resource that is shared, or whose kind can't be shared.
        """
        if not isinstance(user, User):
            # sharing is None for a model that can't be shared, e.g. a chat session.
            return self.sharing in (None, self.SharingChoices.SHARED)
        if self.user_profile.user_id == user.pk:  # type: ignore[attr-defined]
            return True
        rows = type(self).objects.filter(pk=self.pk)
        visible = type(self).restrict_readable(rows, user)
        return visible.exists()


__all__ = [
    "OwnedResourceSharing",
]
