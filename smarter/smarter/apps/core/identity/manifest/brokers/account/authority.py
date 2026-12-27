"""
Account numbers: the rules by which a manifest may give an account its number.

An account number, such as ``1234-5678-9012``, is how manifests refer to an account: a student's manifest lists the
number of the course, and a course's manifest the number of its department. Usually, Smarter chooses a random number for
a new account. That doesn't work for an organization that applies the same manifests to two platforms, because the
student's manifest would be right on only one of them. An Account manifest may therefore specify the number.

**How it works**

For example, a superuser applies a manifest with the number ``1234-5678-9012``.
:meth:`AccountBrokerAuthority.apply_account_number`, which ``apply()`` calls before it saves the account, decides what
happens:

- If the account is new, it gets the number, unless another account already has it. In that case, the manifest is
  refused.
- If the account exists and has this number, nothing changes.
- If the account exists and has another number, the manifest is refused.

A number is permanent, because any number of other manifests may already refer to it.
"""

from smarter.apps.core.account.models import Account
from smarter.apps.core.journal.enum import SmarterJournalCliCommands

from .common import (
    SAMAccountBrokerError,
)
from .conversion import (
    AccountBrokerConversion,
)


class AccountBrokerAuthority(AccountBrokerConversion):
    """
    The part of the Account broker that assigns an account its number.

    It extends :class:`~smarter.apps.core.identity.manifest.brokers.account.conversion.AccountBrokerConversion`, whose
    ``manifest`` contains the requested number. It does not check who the user is: only superusers reach it, because
    ``apply()`` rejects everyone else first.
    """

    def apply_account_number(self, brokered_account: Account, command: SmarterJournalCliCommands) -> None:
        """
        Give a new account the number in the manifest's ``metadata.accountNumber``, if there is one.

        The number of an existing account never changes, so for an existing account this method only checks that the
        manifest agrees. The account is modified, but not saved.

        :param brokered_account: The account, which is new if it has no primary key.
        :param command: The command that is being processed, which the error reports.
        :raises SAMAccountBrokerError: If the number belongs to another account, or differs from the existing account's
            own.
        """
        manifest = self.manifest
        if manifest is None or not manifest.metadata.accountNumber:
            return
        account_number = str(manifest.metadata.accountNumber)
        if brokered_account.pk is not None:
            if brokered_account.account_number != account_number:
                raise SAMAccountBrokerError(
                    message=f"Account {brokered_account.account_number}'s number can't change to {account_number}.",
                    thing=self.kind,
                    command=command,
                )
            return
        if Account.objects.filter(account_number=account_number).exists():
            raise SAMAccountBrokerError(
                message=f"Another account already has the number {account_number}.", thing=self.kind, command=command
            )
        brokered_account.account_number = account_number
