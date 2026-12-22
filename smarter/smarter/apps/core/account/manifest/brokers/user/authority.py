"""Who may change a User and its memberships, and how the User broker applies them: accounts, fields and password."""

from smarter.apps.core.account.manifest.brokers.user.common import (
    SAMUserBrokerError,
    logger,
)
from smarter.apps.core.account.manifest.brokers.user.conversion import (
    UserBrokerConversion,
)
from smarter.apps.core.account.manifest.models.user.spec import (
    SAMUserAccountMembership,
)
from smarter.apps.core.account.models import (
    Account,
    User,
    UserProfile,
    user_administers_account,
)
from smarter.apps.core.journal.enum import SmarterJournalCliCommands
from smarter.apps.core.platform import services
from smarter.lib.manifest.broker import (
    SAMBrokerNotFoundError,
)
from smarter.lib.typing import required


class UserBrokerAuthority(UserBrokerConversion):
    """Who may change a user and its memberships, and applying them: accounts, fields and password."""

    def check_authority_over_memberships(self, command: SmarterJournalCliCommands) -> None:
        """
        Refuse ``spec.accounts`` that list an account which the applier doesn't administer, unless a superuser applies it.

        :param command: The command, for the error.
        :raises SAMUserBrokerError: if a listed account isn't one that the applier administers.
        """
        if self.manifest is None or self.manifest.spec.accounts is None:
            return
        if not isinstance(self.user, User):
            return
        if self.user.is_superuser:
            return
        for membership in self.manifest.spec.accounts:
            applier_profile = UserProfile.objects.filter(
                user=self.user, account__account_number=membership.accountNumber
            ).first()
            if not user_administers_account(self.user, applier_profile):
                raise SAMUserBrokerError(
                    message=f"Only an administrator of account {membership.accountNumber} may add users to it.",
                    thing=self.kind,
                    command=command,
                )

    def apply_memberships(self, brokered_user: User, memberships: list[SAMUserAccountMembership]) -> None:
        """
        Create each of the user's listed memberships that is missing, and update the others.

        A membership that the list omits is left as it is: deleting a profile deletes every resource that it owns.

        :param brokered_user: The user, saved.
        :param memberships: ``spec.accounts``.
        :raises SAMBrokerNotFoundError: if a listed account doesn't exist.
        """
        manifest = required(self.manifest, "manifest")
        tags = set(manifest.metadata.tags) if manifest.metadata.tags else set()
        for membership in memberships:
            account = Account.objects.filter(account_number=membership.accountNumber).first()
            if account is None:
                raise SAMBrokerNotFoundError(
                    f"Account {membership.accountNumber} does not exist.",
                    thing=self.kind,
                    command=SmarterJournalCliCommands.APPLY,
                )
            user_profile = UserProfile.objects.filter(user=brokered_user, account=account).first()
            if user_profile is None:
                user_profile = UserProfile(account=account, user=brokered_user, name=manifest.metadata.name)
            user_profile.is_account_admin = membership.isAccountAdmin
            user_profile.description = manifest.metadata.description
            user_profile.version = manifest.metadata.version
            user_profile.tags = tags
            user_profile.annotations = manifest.metadata.annotations
            user_profile.save()
            logger.debug(
                "user id %s belongs to account %s, administrator: %s",
                brokered_user.pk,
                membership.accountNumber,
                membership.isAccountAdmin,
            )

    def apply_own_account_profile(self, brokered_user: User) -> None:
        """
        Create or update the user's profile in the account of whoever applies the manifest, which has no ``spec.accounts``.

        :param brokered_user: The user, saved.
        """
        manifest = required(self.manifest, "manifest")
        # in this account only: brokered_user_profile may be, for a superuser, the user's profile in another one.
        brokered_user_profile = UserProfile.objects.filter(user=brokered_user, account=self.account).first()
        if not brokered_user_profile:
            brokered_user_profile = UserProfile(
                account=self.account,
                user=brokered_user,
                name=manifest.metadata.name,
            )
            self.brokered_user_profile = brokered_user_profile
            logger.debug(
                "Created new (unsaved) UserProfile instance for %s",
                self.kind,
            )
        brokered_user_profile.description = manifest.metadata.description
        brokered_user_profile.version = manifest.metadata.version
        # Convert tags to set for TaggableManager compatibility
        tags = set(manifest.metadata.tags) if manifest.metadata.tags else set()
        brokered_user_profile.tags = tags
        brokered_user_profile.annotations = manifest.metadata.annotations
        brokered_user_profile.save()
        brokered_user_profile.refresh_from_db()

    def apply_user_fields(self, brokered_user: User) -> None:
        """
        Copy the manifest's ``spec.config`` onto the user, and set their password if ``passwordSecret`` names a Secret.

        Fields that a manifest may not change, e.g. ``username`` and ``is_superuser``, are left as they are.

        :param brokered_user: The user, not yet saved.
        """
        readonly_fields = ["id", "date_joined", "last_login", "username", "is_superuser", "tags", "user_profile"]
        data = self.manifest_to_django_orm()
        for field in readonly_fields:
            data.pop(field, None)
        # the name of a Secret, not a field of User.
        password_secret_name = data.pop("password_secret", None)
        for key, value in data.items():
            setattr(brokered_user, key, value)
            logger.debug("Setting %s to %s", key, value)
        if password_secret_name:
            self.set_password_from_secret(brokered_user, password_secret_name)

    def set_password_from_secret(self, brokered_user: User, secret_name: str) -> None:
        """
        Set the user's password to the value of the Secret that ``passwordSecret`` names.

        The Secret is the applier's own, else one of their account's that they manage, never another account's: see
        :func:`smarter.apps.core.secret.utils.resolve_secret`. Unlike other references, it is not found through the account
        tree, because its value becomes a credential. Its value is never logged.

        :param brokered_user: The user, not yet saved.
        :param secret_name: The Secret's name.
        :raises SAMBrokerNotFoundError: if no Secret of that name may be read, or it has no value.
        """
        if not isinstance(self.user_profile, UserProfile):
            raise SAMBrokerNotFoundError(
                f"Secret {secret_name} can't be found without the applier's profile.",
                thing=self.kind,
                command=SmarterJournalCliCommands.APPLY,
            )
        # the secret app, which is built on this one, finds the Secret: see smarter.apps.core.platform.services.
        secret = services.resolve_secret(secret_name, self.user_profile)
        if secret is None:
            raise SAMBrokerNotFoundError(
                f"Secret {secret_name} not found in the account of {self.user_profile}, or not yours to use.",
                thing=self.kind,
                command=SmarterJournalCliCommands.APPLY,
            )
        password = secret.get_secret(update_last_accessed=False)
        if not password:
            raise SAMBrokerNotFoundError(
                f"Secret {secret_name} has no value.", thing=self.kind, command=SmarterJournalCliCommands.APPLY
            )
        brokered_user.set_password(password)
        logger.debug(
            "set the password of user %s from Secret id %s",
            brokered_user.username,
            secret.pk,
        )

    def check_authority_over_user(self, command: SmarterJournalCliCommands) -> None:
        """
        Refuse a User manifest that reaches beyond the applier's own account, unless a superuser applies it.

        A user is found by username across the whole platform. So an account administrator could otherwise change a
        user of another account, e.g. their email, or deactivate them. And ``isStaff`` sets ``User.is_staff``, which
        opens the Django admin site and administers every account the user belongs to, so an administrator of one
        account, through ``UserProfile.is_account_admin``, could otherwise make themselves staff.

        ``passwordSecret`` sets the user's password, so only a superuser may use it: an account's administrator could
        otherwise take over a user who also belongs to other accounts, e.g. a company's chief executive.

        :param command: The command, for the error.
        :raises SAMUserBrokerError: if an existing user doesn't belong to the applier's account, a user who isn't
            staff would change a user's ``is_staff``, or anyone but a superuser sets ``passwordSecret``.
        """
        if not isinstance(self.user, User):
            return
        if self.user.is_superuser:
            return
        if self.manifest is not None and self.manifest.spec.config.passwordSecret:
            raise SAMUserBrokerError(
                message="Only a superuser may set a user's password with passwordSecret.",
                thing=self.kind,
                command=command,
            )
        existing = self.brokered_user
        if isinstance(existing, User) and existing.pk:
            member = UserProfile.objects.filter(user=existing, account=self.account).exists()
            if not member:
                raise SAMUserBrokerError(
                    message=f"User {existing.username} belongs to another account.",
                    thing=self.kind,
                    command=command,
                )
        if self.user.is_staff:
            return
        current_is_staff = False
        if isinstance(existing, User):
            current_is_staff = existing.is_staff
        requested_is_staff = current_is_staff
        if self.manifest is not None and self.manifest.spec.config.isStaff is not None:
            requested_is_staff = bool(self.manifest.spec.config.isStaff)
        if requested_is_staff != current_is_staff:
            raise SAMUserBrokerError(
                message="Only staff may change whether a user is staff.",
                thing=self.kind,
                command=command,
            )
