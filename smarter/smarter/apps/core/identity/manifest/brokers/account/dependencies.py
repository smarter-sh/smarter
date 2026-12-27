"""
The dependencies of an account: the users who belong to it.

An administrator who looks at an account wants to know who is in it. ``smarter describe`` lists the users in the
manifest's ``status.dependencies``, where every kind reports the resources that rely on it.

What the users own isn't listed here. An LLMClient belongs to a user's membership of the account, so it is a dependency
of the user: see :mod:`smarter.apps.core.identity.manifest.brokers.user.dependencies`.

For most kinds, dependencies also prevent the deletion of a resource. An account has no ``delete`` command, so here they
are only informative.
"""

from typing import List

from smarter.apps.core.account.models import Account, UserProfile
from smarter.apps.core.manifest.broker import (
    SAMDependency,
    SAMDependents,
    memoized_dependencies,
)

from .authority import (
    AccountBrokerAuthority,
)


class AccountBrokerDependencies(AccountBrokerAuthority):
    """
    The part of the Account broker that reports which users belong to the account.

    It extends :class:`~smarter.apps.core.identity.manifest.brokers.account.authority.AccountBrokerAuthority`.
    :meth:`dependents` queries the database, and :meth:`dependencies` creates a User broker from each row.

    Unlike other kinds, an account cannot use the generic ``dependency_brokers()``, which reads a resource's name from
    its ``name`` field, because a ``User`` has a ``username`` instead.
    """

    @classmethod
    def dependents(cls, instance: Account) -> SAMDependents:
        """
        Return the users who belong to an account, as their UserProfiles.

        A User has no ``name`` field, so :meth:`dependencies` creates the User brokers itself, with each user's
        username. Do not pass these rows to ``dependency_brokers()``.

        :param instance: The account.
        :returns: One pair, of the User kind and the UserProfiles of the account's users.
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.core.platform.sam.kinds import SAMKinds

        return [(SAMKinds.USER.value, UserProfile.objects.filter(account=instance).select_related("user"))]

    @classmethod
    def references(cls, instance: Account) -> SAMDependents:
        """
        Return the resources that an account uses, of which there are none.

        :param instance: The account.
        :returns: An empty list.
        """
        return []

    @memoized_dependencies
    def dependencies(self) -> List[SAMDependency]:
        """
        Return a broker for each user who belongs to this account.

        :returns: The User brokers, or an empty list if the account does not exist.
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
