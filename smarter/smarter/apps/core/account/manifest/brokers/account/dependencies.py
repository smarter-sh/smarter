"""The resources that belong to an Account, which the Account broker reports, and those that it uses."""

from typing import List

from smarter.apps.core.account.manifest.brokers.account.authority import (
    AccountBrokerAuthority,
)
from smarter.apps.core.account.models import Account, UserProfile
from smarter.lib.manifest.broker import (
    SAMDependency,
    SAMDependents,
    memoized_dependencies,
)


class AccountBrokerDependencies(AccountBrokerAuthority):
    """The resources that belong to an Account, and those that it uses."""

    @classmethod
    def dependents(cls, instance: Account) -> SAMDependents:
        """Return the users that belong to an Account, as their UserProfiles.

        A User has no ``name`` field, so :meth:`dependencies` builds the User brokers itself, from
        these UserProfiles, with each user's username. Don't pass these rows to
        :meth:`dependency_brokers`.

        :param instance: The Account.
        :type instance: Account
        :return: The UserProfiles of the Account's users.
        :rtype: SAMDependents
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.core.platform.sam.kinds import SAMKinds

        return [(SAMKinds.USER.value, UserProfile.objects.filter(account=instance).select_related("user"))]

    @classmethod
    def references(cls, instance: Account) -> SAMDependents:
        """Return the resources that an Account uses: none.

        :param instance: The Account.
        :type instance: Account
        :return: An empty list.
        :rtype: SAMDependents
        """
        return []

    @memoized_dependencies
    def dependencies(self) -> List[SAMDependency]:
        """Return brokers for the Users that belong to this Account.

        :return: A User broker for each of the Account's users.
        :rtype: List[SAMDependency]
        """
        account = self.brokered_account
        if not account:
            return []
        retval: List[SAMDependency] = []
        for kind, user_profiles in self.dependents(account):
            for user_profile in user_profiles:
                # dependents() returns only UserProfiles, typed as plain Models.
                if not isinstance(user_profile, UserProfile):
                    continue
                user = user_profile.user
                broker = self.dependency_broker(kind, user, name=user.username, user_profile=user_profile)  # type: ignore[arg-type]
                retval.append(broker)
        return retval
