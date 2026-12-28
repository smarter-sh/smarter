"""
The ``initialize_account`` command, which prepares an account for its users: its admin, and its own example resources.

It creates the account and its admin user, then loads the account's copies of the example plugins and LLMClients from
GitHub, and deploys the LLMClients. With ``--all``, it updates the example resources of every account that exists.

.. code-block:: console

    python manage.py initialize_account --account_number 1234-5678-9012 --company_name "Example" --username alice --password secret
    python manage.py initialize_account --all
"""

from typing import Optional

from django.core.management import call_command
from django.core.management.base import CommandError

from smarter.apps.core.account.caching import get_cached_smarter_admin_user_profile
from smarter.apps.core.account.membership import set_account_admin
from smarter.apps.core.account.models import Account, User, UserProfile
from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.apps.frontoffice.llmclient.const import (
    EXAMPLE_MANIFESTS_REPOSITORY_URL,
    STACKADEMY_REPOSITORY_URL,
)
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.management.base import SmarterCommand
from smarter.lib.django.validators import SmarterValidator
from smarter.lib.typing import required

logger = logging.getSmarterLogger(__name__)

EXAMPLE_KINDS_PER_ACCOUNT = [
    SAMKinds.STATIC_PLUGIN_V2.value,
    SAMKinds.SQL_PLUGIN.value,
    SAMKinds.API_PLUGIN.value,
    SAMKinds.SKILL_PLUGIN.value,
    SAMKinds.WEBSEARCH_PLUGIN.value,
    SAMKinds.IMAGE_SEARCH_PLUGIN.value,
    SAMKinds.LLM_CLIENT.value,
]
"""The kinds of the example manifests of which each account gets its own copy: the plugins, and the LLMClients that use them."""


class Command(SmarterCommand):
    """
    Create an account with its admin user and its example resources, or update those of an existing account.

    The resources come from two repositories, `smarter-sh/example-manifests
    <https://github.com/smarter-sh/example-manifests>`__ and `smarter-sh/stackademy
    <https://github.com/smarter-sh/stackademy>`__. Only the kinds of :data:`EXAMPLE_KINDS_PER_ACCOUNT` are copied to
    each account. The other examples, such as the Guardrails, Connections and Secrets, belong to the Smarter admin, and
    every account may use them.
    """

    @staticmethod
    def make_account_admin(user: User, account_number: str) -> UserProfile:
        """
        Make the user a member and administrator of the account, and only of that account.

        :param user: The user.
        :param account_number: The account.
        :returns: The user's profile in the account.
        """
        account = Account.objects.get(account_number=account_number)
        user_profile, _ = UserProfile.objects.get_or_create(user=user, account=account)
        set_account_admin(user_profile)
        return user_profile

    def initialize_account(
        self, account_number: str, username: str, email: str, password: Optional[str], company_name: Optional[str]
    ) -> None:
        """
        Create or update an account, its admin user, and its example resources.

        1. Create the account, if it doesn't exist.
        2. Create the user as the account's admin. If the user exists and a password is given, set their password and
           email address, and make them the account's admin.
        3. Load the example plugins and LLMClients from GitHub, and deploy the LLMClients.
        4. Load Stackademy's plugins and LLMClients from GitHub, and deploy the LLMClients.

        A repository that can't be loaded completely is logged as an error, and doesn't stop the others.

        :meth:`initialize_all_accounts` passes the Smarter admin's username, without a password, so that the Smarter
        admin owns the resources, and stays the same user.

        :param account_number: The account's number.
        :param username: The user who is the account's admin, and owns the resources.
        :param email: The user's email address, which is saved with the password.
        :param password: The user's password, or None to leave an existing user as they are.
        :param company_name: The name of the account's company.
        :raises CommandError: If the account or its admin user couldn't be created or updated.
        """
        msg = f"Initializing account {account_number} {company_name} with admin user {username}..."
        self.stdout.write(self.style.NOTICE(msg))
        logger.info(msg)

        # 1. Create the Account.
        call_command("create_account", account_number=account_number, company_name=company_name)

        # 2. Create an admin user for the Account.
        try:
            user = User.objects.get(username=username)

            if password:
                user.set_password(password)
                user.email = email
                # the account's administrator, not the platform's: never a superuser, who may read every
                # account. is_staff is how the web console recognizes an account's administrator.
                user.is_staff = True
                user.save()
                self.make_account_admin(user, account_number)
                msg = f"Updated the existing User '{username}' for account {account_number}."
                self.stdout.write(self.style.NOTICE(msg))
                logger.info(msg)
            else:
                msg = f"User '{username}' already exists for account {account_number}. No password provided, so the existing password will be left unchanged."
                self.stdout.write(self.style.WARNING(msg))
                logger.warning(msg)

        except User.DoesNotExist:
            if not password:
                msg = f"There is no user {username}, and no password to create it with. Add --password."
                self.stdout.write(self.style.ERROR(msg))
                logger.error(msg)
                self.handle_completed_failure(msg=msg)
                raise CommandError(msg)  # pylint: disable=raise-missing-from
            call_command(
                "create_user",
                account_number=account_number,
                username=username,
                email=email,
                password=password,
                first_name="Account",
                last_name="Admin",
                admin=True,
            )
        # pylint: disable=broad-except
        except Exception as e:
            msg = f"Failed to create or update the admin user for account {account_number}: {str(e)}"
            self.stdout.write(self.style.ERROR(msg))
            logger.error(msg)
            self.handle_completed_failure(msg=msg)
            raise CommandError(msg) from e

        # 3. The account's own copies of the example plugins and LLMClients, deployed. The other examples,
        # e.g. the Guardrails, MCPClients and Proxies, belong to the Smarter admin, which initialize_platform
        # applies, and every account may use them.

        try:
            call_command(
                "load_from_github",
                url=EXAMPLE_MANIFESTS_REPOSITORY_URL,
                account_number=account_number,
                username=username,
                include_kind=EXAMPLE_KINDS_PER_ACCOUNT,
                skip_missing_references=True,
                deploy=True,
            )
        except (CommandError, SystemExit) as e:
            # one example that fails, e.g. for a Secret that this platform has not set, must not prevent
            # the rest of the account's initialization.
            logger.error(
                "load_from_github %s failed for account %s: %s",
                EXAMPLE_MANIFESTS_REPOSITORY_URL,
                account_number,
                e,
            )

        # 4. The account's own copy of the Stackademy project's plugins and LLMClients, deployed. Its
        # Secrets and Connections belong to the Smarter admin, which initialize_platform applies, and
        # which shares them with every account (ADR-036): the plugins find them there. Without its
        # Budget, which only a superuser may apply, and which initialize_platform applies once, to the
        # Smarter account's LLMClient: a Budget's resources are declarative, so applying it here would
        # move it to this account's. Its LLMClients are verified by initialize_platform, rather than
        # with billable prompts each time that an account is created.

        try:
            call_command(
                "load_from_github",
                url=STACKADEMY_REPOSITORY_URL,
                account_number=account_number,
                username=username,
                include_kind=EXAMPLE_KINDS_PER_ACCOUNT,
                deploy=True,
            )
        except (CommandError, SystemExit) as e:
            # a Stackademy resource that fails must not prevent the rest of the account's initialization.
            logger.error(
                "load_from_github %s failed for account %s: %s",
                STACKADEMY_REPOSITORY_URL,
                account_number,
                e,
            )

        logger.info("Account %s initialized successfully.", account_number)

    def initialize_all_accounts(self) -> bool:
        """
        Update the example resources of every account that exists, so that each has their most recent versions.

        An account that raises an error is logged, and doesn't stop the others.

        :returns: True if no account raised an error.
        """
        retval = True
        accounts = Account.objects.all()
        smarter_admin_user_profile = get_cached_smarter_admin_user_profile()
        for account in accounts:
            try:
                account_number = required(account.account_number, f"account {account.pk} account_number")
                self.initialize_account(
                    account_number=account_number,
                    username=smarter_admin_user_profile.user.username,
                    email=f"{account_number}_admin@{smarter_settings.platform_root_domain}",
                    password=None,
                    company_name=account.company_name,
                )
            # SystemExit: a command that fails exits, which must not stop the other accounts.
            # pylint: disable=broad-except
            except (Exception, SystemExit) as e:
                msg = f"Failed to initialize account {account.account_number}: {str(e)}"
                self.stdout.write(self.style.ERROR(msg))
                logger.error(msg)
                retval = False
                continue
        return retval

    def add_arguments(self, parser):
        """
        Add the options that describe the account and its admin user, and ``--all``.

        :param parser: The command's parser.
        """
        parser.add_argument(
            "--account_number",
            type=str,
            help="The account's number, e.g. 1234-5678-9012. Required, unless --all is given.",
        )
        parser.add_argument(
            "--username",
            type=str,
            help="The username for the admin account for this Account.",
        )
        parser.add_argument("--email", type=str, help="The email address of the account's admin user.")
        parser.add_argument(
            "--password", type=str, help="The password of the account's admin user. Required, unless --all is given."
        )
        parser.add_argument(
            "--company_name",
            type=str,
            help="The company name for the Account.",
        )
        parser.add_argument(
            "--all",
            action="store_true",
            help="Initialize all accounts.",
        )

    def _check_account_number(self, account_number: Optional[str]) -> str:
        """
        Check the ``--account_number`` option.

        :param account_number: The option's value, or None.
        :returns: The account number.
        :raises CommandError: If it is missing, or isn't a valid account number.
        """
        if not account_number:
            msg = "account number is required."
            raise CommandError(msg)
        if not SmarterValidator.is_valid_account_number(account_number):
            msg = f"account number {account_number} is not valid."
            raise CommandError(msg)
        return account_number

    def _check_username(self, username: Optional[str]) -> str:
        """
        Check the ``--username`` option.

        :param username: The option's value, or None.
        :returns: The username.
        :raises CommandError: If it is missing, or isn't a valid username.
        """
        if not username:
            msg = "username is required."
            raise CommandError(msg)
        if not SmarterValidator.is_valid_username(username):
            msg = f"username {username} is not valid."
            raise CommandError(msg)
        return username

    def _email_or_default(self, email: Optional[str], username: str) -> str:
        """
        Return the ``--email`` option, or a default address on the platform's root domain.

        :param email: The option's value, or None.
        :param username: The ``--username`` option, which the default address is made of.
        :returns: The email, if it is valid; otherwise ``<username>@<platform root domain>``, with a warning.
        """
        if not email:
            email = f"{username}@{smarter_settings.platform_root_domain}"
            msg = f"No email provided, using the default value: {email}"
            self.stdout.write(self.style.WARNING(msg))
            logger.warning(msg)
        if not SmarterValidator.is_valid_email(email):
            email = f"{username}@{smarter_settings.platform_root_domain}"
            msg = f"No email provided, using the default value: {email}"
            self.stdout.write(self.style.WARNING(msg))
            logger.warning(msg)
        return email

    def handle(self, *args, **options):
        """
        Initialize the account that the options describe, or, with ``--all``, every account that exists.

        :param args: Unused.
        :param options: The command's options. Without ``--all``, the account number, username, password and company
            name are required. The default email address is ``<username>@<platform root domain>``.
        :raises CommandError: If a required option is missing or not valid, or an account couldn't be initialized.
        """
        self.handle_begin()

        all_accounts = options.get("all")
        if all_accounts:
            if not self.initialize_all_accounts():
                raise CommandError("Some accounts could not be initialized. See the errors above.")
            self.handle_completed_success()
            return

        # ----------------------------------------------------------------------
        # we're only initializing a single account.
        # ----------------------------------------------------------------------

        account_number = self._check_account_number(options.get("account_number"))
        username = self._check_username(options.get("username"))
        email = self._email_or_default(options.get("email"), username)

        password = options.get("password")
        if not password:
            msg = "password is required."
            raise CommandError(msg)

        company_name = options.get("company_name")
        if not company_name:
            msg = "company name is required."
            raise CommandError(msg)

        self.initialize_account(
            account_number=account_number,
            username=username,
            email=email,
            password=password,
            company_name=company_name,
        )

        self.handle_completed_success()
