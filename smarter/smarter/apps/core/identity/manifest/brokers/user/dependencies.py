"""
The dependencies of a user: everything on the platform that belongs to the person.

Someone who leaves an organization usually leaves resources behind: an LLMClient that customers use, or a Secret that
other resources need. Deleting the user would delete them too, without a warning. The User broker therefore reports
everything that the user owns as a dependency. ``smarter describe`` lists the resources, and ``smarter delete`` refuses
to delete the user while any of them still belongs to that user.

The search covers every kind of resource, in all of the user's accounts.
:func:`~smarter.apps.core.identity.manifest.brokers.owned.owned_models` supplies the models to search, so the resources
of a new kind are included automatically.
"""

from typing import List

from smarter.apps.core.account.models import (
    User,
)
from smarter.apps.core.identity.manifest.brokers.owned import owned_models
from smarter.apps.core.manifest.broker import (
    SAMDependency,
    SAMDependents,
    memoized_dependencies,
)

from .authority import (
    UserBrokerAuthority,
)


class UserBrokerDependencies(UserBrokerAuthority):
    """
    The part of the User broker that reports which resources the user owns.

    It extends :class:`~smarter.apps.core.identity.manifest.brokers.user.authority.UserBrokerAuthority`.
    :meth:`dependents` queries the database for the resources of every kind, in all of the user's accounts, and
    :meth:`dependencies` creates a broker for each one. ``delete()`` checks them before it deletes the user.
    """

    @classmethod
    def dependents(cls, instance: User) -> SAMDependents:
        """
        Return the resources that a user owns, in all of the user's accounts.

        :param instance: The user.
        :returns: A pair for each model, of its kind and the rows that the user owns. The kind is None for plugins, each
            of which has a kind of its own.
        """
        retval: SAMDependents = []
        for kind, model in owned_models():
            owned = model.objects.filter(user_profile__user=instance)
            retval.append((kind, owned))
        return retval

    @classmethod
    def references(cls, instance: User) -> SAMDependents:
        """
        Return the resources that a user uses, of which there are none.

        :param instance: The user.
        :returns: An empty list.
        """
        return []

    @memoized_dependencies
    def dependencies(self) -> List[SAMDependency]:
        """
        Return a broker for each resource that this user owns.

        :returns: The brokers, or an empty list if the user does not exist.
        """
        return self.dependency_brokers_for(self.brokered_user)
