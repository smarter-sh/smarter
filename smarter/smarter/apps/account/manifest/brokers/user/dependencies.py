"""The resources that a User owns, which the User broker reports, and those that it uses."""

from typing import List

from smarter.apps.account.manifest.brokers.user.authority import UserBrokerAuthority
from smarter.apps.account.models import (
    User,
)
from smarter.lib.manifest.broker import (
    SAMDependency,
    SAMDependents,
    memoized_dependencies,
)


class UserBrokerDependencies(UserBrokerAuthority):
    """The resources that a User owns, and those that it uses."""

    @classmethod
    def dependents(cls, instance: User) -> SAMDependents:
        """Return the resources that a User owns.

        Deleting a User also deletes every resource that it owns, so they must be deleted, or
        moved to another owner, first.

        :param instance: The User.
        :type instance: User
        :return: The resources of each kind that the User owns. Its plugins have their own kinds.
        :rtype: SAMDependents
        """
        # brokers.py imports this module's broker, so it is imported here, when it is first needed.
        # pylint: disable=import-outside-toplevel
        from smarter.apps.api.v1.cli.brokers import Brokers

        retval: SAMDependents = []
        for kind, model in Brokers.owned_models():
            owned = model.objects.filter(user_profile__user=instance)
            retval.append((kind, owned))
        return retval

    @classmethod
    def references(cls, instance: User) -> SAMDependents:
        """Return the resources that a User uses: none.

        :param instance: The User.
        :type instance: User
        :return: An empty list.
        :rtype: SAMDependents
        """
        return []

    @memoized_dependencies
    def dependencies(self) -> List[SAMDependency]:
        """Return brokers for the resources that this User owns.

        Deleting a User also deletes every resource that it owns, so they must be deleted, or
        moved to another owner, first.

        :return: A broker for each resource that the User owns.
        :rtype: List[SAMDependency]
        """
        return self.dependency_brokers_for(self.brokered_user)
