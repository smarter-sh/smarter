"""
Authority over users: who may change a person's user, and how the changes are applied.

A person has one user on the whole platform, but may belong to several accounts. Suppose that the chief executive of a
company also belongs to the account of a small project. If the project's administrator could change the executive's
email address or password, they could sign in as the executive, and reach every account of the company. The checks in
this module prevent that.

**What it provides**

- **The checks**: :meth:`~UserBrokerAuthority.check_authority_over_user` and
  :meth:`~UserBrokerAuthority.check_authority_over_memberships`.
- **The changes**: :meth:`~UserBrokerAuthority.apply_user_fields` copies the person's details.
  :meth:`~UserBrokerAuthority.apply_memberships` creates a membership for each account in ``spec.accounts``, or
  :meth:`~UserBrokerAuthority.apply_own_account_profile` creates one in the account of whoever applies the manifest, if
  it lists none.

**Rules**

A superuser may make any change. For anyone else:

- An existing user must already belong to the account of whoever applies the manifest.
- Only staff may change ``isStaff``. It opens the Django admin site, and makes the person an administrator of every
  account to which they belong.
- ``passwordSecret``, which sets the person's password, is refused.
- Each account in ``spec.accounts`` must be one that the person who applies the manifest administers.

At present, ``apply()`` refuses everyone but superusers before it makes these checks, so they are a second line of
defense.
"""

from smarter.apps.core.account.models import (
    Account,
    User,
    UserProfile,
    user_administers_account,
)
from smarter.apps.core.identity.manifest.models.user.spec import (
    SAMUserAccountMembership,
)
from smarter.apps.core.journal.enum import SmarterJournalCliCommands
from smarter.apps.core.platform import services
from smarter.lib.manifest.broker import (
    SAMBrokerNotFoundError,
)
from smarter.lib.typing import required

from .common import (
    SAMUserBrokerError,
    logger,
)
from .conversion import (
    UserBrokerConversion,
)


class UserBrokerAuthority(UserBrokerConversion):
    """
    The part of the User broker that checks who may change a user, and writes the changes.

    It extends :class:`~smarter.apps.core.identity.manifest.brokers.user.conversion.UserBrokerConversion`, whose
    ``manifest`` contains the requested changes. Only ``apply()`` uses it, in two steps:

    - **Check**: :meth:`check_authority_over_user` and :meth:`check_authority_over_memberships` raise an exception
      before anything is written.
    - **Write**: :meth:`apply_user_fields`, and :meth:`apply_memberships` or :meth:`apply_own_account_profile`, change
      the user and their profiles. ``apply()`` runs them in one transaction.

    No method removes a membership, because deleting a profile deletes every resource that it owns.
    """

    def check_authority_over_memberships(self, command: SmarterJournalCliCommands) -> None:
        """
        Check that the applier administers every account in the manifest's ``spec.accounts``.

        A superuser passes the check, as does a manifest without ``spec.accounts``.

        :param command: The command that is being processed, which the error reports.
        :raises SAMUserBrokerError: If the applier does not administer one of the accounts.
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
        Create each membership in the list that the user lacks, and update the others.

        The manifest's description, version, tags and annotations are copied onto every listed profile. A membership
        that the list omits is left unchanged, because deleting a profile deletes every resource that it owns.

        :param brokered_user: The user, who must already be saved.
        :param memberships: The manifest's ``spec.accounts``.
        :raises SAMBrokerNotFoundError: If one of the accounts does not exist.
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
        Create or update the user's profile in the account of whoever applies the manifest.

        ``apply()`` calls it for a manifest without ``spec.accounts``.

        :param brokered_user: The user, who must already be saved.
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
        Copy the manifest's ``spec.config`` onto the user, and set the password if ``passwordSecret`` names a Secret.

        Fields that a manifest may not change, such as ``username`` and ``is_superuser``, are left unchanged. The user
        is modified, but not saved.

        :param brokered_user: The user.
        :raises SAMBrokerNotFoundError: If the Secret cannot be used, as :meth:`set_password_from_secret` describes.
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

        The Secret must be the applier's own, or one of the applier's account that they manage: see
        :func:`smarter.apps.core.secret.utils.resolve_secret`. Unlike other references, it is not looked up through the
        account tree, because its value becomes a credential. The value is never logged. The user is modified, but not
        saved.

        :param brokered_user: The user.
        :param secret_name: The Secret's name.
        :raises SAMBrokerNotFoundError: If the applier has no profile, may use no Secret of that name, or the Secret has
            no value.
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
        Check that the applier may make the manifest's changes to the user.

        A user is found by username across the whole platform. Without this check, an administrator of one account
        could:

        - change the email address of a user of another account, or deactivate them;
        - become staff through ``isStaff``, which sets ``User.is_staff`` and so opens the Django admin site, although
          their own role is only ``UserProfile.is_account_admin``;
        - take over a user who also belongs to other accounts, such as a company's chief executive, by setting their
          password with ``passwordSecret``.

        A superuser passes the check.

        :param command: The command that is being processed, which the error reports.
        :raises SAMUserBrokerError: If an existing user does not belong to the applier's account, an applier who is not
            staff would change ``is_staff``, or the manifest sets ``passwordSecret``.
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
