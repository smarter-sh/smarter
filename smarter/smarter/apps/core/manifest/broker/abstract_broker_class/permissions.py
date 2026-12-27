"""
The sixth layer of the abstract broker: whether the user may change the resource.

People use many resources that belong to somebody else, because colleagues share them. Changing one is reserved for its
owner and the administrators. A broker checks this with one of two methods:

- ``verify_ownership()``, for a resource that has an owner.
- ``constrain_to_superuser()``, for what concerns the entire platform, such as an Account or a Provider.

Both raise ``SAMBrokerPermissionError``, whose message tells the user why the command was refused.
"""

from typing import (
    Optional,
)

from smarter.apps.core.account.models import (
    MetaDataWithOwnershipModel,
    User,
)
from smarter.apps.core.journal.enum import (
    SmarterJournalCliCommands,
)
from smarter.lib.manifest.broker.error_classes import (
    SAMBrokerPermissionError,
)

from .orm import BrokerOrm
from .types import MetaModelT, ModelT


class BrokerPermissions(BrokerOrm[ModelT, MetaModelT]):
    """
    The checks that a broker makes before it changes a resource.

    It is the sixth layer of :class:`~smarter.apps.core.manifest.broker.abstract_broker_class.AbstractBroker`, and is
    used only as a part of it.

    Each kind's own commands call the check that applies to them, before they change anything.
    """

    def verify_ownership(
        self, instance: Optional[MetaDataWithOwnershipModel], command: SmarterJournalCliCommands
    ) -> None:
        """
        Raise an error unless the user may change a resource.

        Users may change the resources that they own. An account's administrators may also change every resource in
        their account, and superusers every resource. A broker that looks up a resource among all those that the user
        can read, which include resources of other users, must call this method before it changes or deletes the
        resource.

        :param instance: The resource's row, or None if it doesn't exist yet, in which case anyone may create it.
        :param command: The command that is being processed.
        :raises SAMBrokerPermissionError: If the resource exists and the user may not change it.

        .. seealso::

            :meth:`~smarter.apps.core.account.models.metadata_with_ownership.SmarterQuerySetWithPermissions.with_ownership_permission_for`
        """
        if instance is None:
            return
        model_class = type(instance)
        rows = model_class.objects.filter(pk=instance.pk)
        owned = rows.with_ownership_permission_for(self.user)
        if owned.exists():
            return
        raise SAMBrokerPermissionError(
            f"{self.kind} {self.name} belongs to another user. You can only change your own {self.kind} manifests.",
            thing=self.kind,
            command=command,
        )

    def constrain_to_superuser(self, command: SmarterJournalCliCommands) -> None:
        """
        Raise an error unless the user is a superuser.

        A broker calls it before a command that changes, or reveals, what belongs to the entire platform rather than to
        one account, e.g. applying an Account, a User or a Provider.

        :param command: The command that is being processed.
        :raises SAMBrokerPermissionError: If the user is not a superuser.
        """
        user = self.user
        if isinstance(user, User) and user.is_superuser:
            return
        raise SAMBrokerPermissionError(
            f"Only superusers can {command.value} {self.kind} manifests.",
            thing=self.kind,
            command=command,
        )
