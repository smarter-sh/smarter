"""Which accounts the diagrams may name to a user."""

from typing import Optional

from smarter.apps.core.account.api.web.administered_accounts import accounts_below
from smarter.apps.core.account.models import Account, User, UserProfile


class NamedAccounts:
    """
    The accounts that a user may know of: every one, for a superuser, or else their own, and for staff those under them.

    :param user: The user.
    """

    def __init__(self, user: User):
        self.sees_all = user.is_superuser
        self.account_ids: set[int] = set()
        if self.sees_all:
            return
        own = UserProfile.objects.filter(user=user).values_list("account_id", flat=True)
        self.account_ids.update(own)
        if user.is_staff:
            self.account_ids.update(accounts_below(user))

    def name_of(self, account: Optional[Account]) -> Optional[str]:
        """
        Return an account's name, if the user may know of it.

        :param account: The account, or None.
        :returns: Its name, or None.
        """
        if account is None:
            return None
        if not self.sees_all and account.pk not in self.account_ids:
            return None
        return account.company_name


__all__ = ["NamedAccounts"]
