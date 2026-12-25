"""
This module provides a Django management command to create or update a user for a given account.

It handles user creation, setting password, sending notification emails, creating UserProfile, and
updating or creating AccountContact as needed.

Classes
========
Command
    Implements the logic for the ``manage.py create_user`` command.

Command-line Arguments
=======================
--account_number : str, required
    The Smarter account number the user should belong to.
--username : str, required
    The username for the new user.
--email : str, required
    The email address for the new user.
--first_name : str, required
    The first name of the new user.
--last_name : str, required
    The last name of the new user.
--password : str, optional
    The password for the new user. If not provided, a random password is generated.
--admin : bool (flag), optional
    Set to true to mark the new user as an admin.
--superuser : bool (flag), optional
    Set to true to make the user a superuser, who may read and manage every account, and is an admin too.
--account_admin : bool (flag), optional
    Make the user an administrator of this account, and only this one. Unlike ``--admin``, it gives no access to the
    Django admin site, and no rights in the user's other accounts. ``--admin`` and ``--superuser`` include it.
--test : bool (flag), optional
    Mark the user's new profile in the account as a test's. They are sent no emails, are left out of the progress
    reports, and are deleted when the platform's unit tests run on this database.
--keep_existing : bool (flag), optional
    Never change an existing user: one who has both the username and the email address is only added to
    the account, and the command fails when another user has either. The web console's Add New User page uses it.
--send_password_email, --no-send_password_email : bool (flag), optional
    Whether to email a new user their password, entered or random. Defaults to the platform's
    ``enable_new_user_password_email`` Waffle switch.
--language : str, optional
    The user's preferred language, one of ``settings.LANGUAGES``, e.g. ``es``, which is stored as
    ``UserProfile.language``. The password email and the welcome email are written in it.
    Defaults to English for a new user, and leaves an existing user's preference unchanged.
--api_key_weeks : int, optional
    How many weeks a student's API key works, 8 by default. A student is any user of an account with
    ``Account.has_students``, a course's. The command emails each of them a new API key, with the instructions for the
    ``smarter`` command-line interface, whenever it runs, for a new user and an existing one. The new key replaces the
    one that they had in the account.

Functionality
=============
- Creates or updates a ``User`` for the provided account.
- Validates the provided email address.
- Sets password (either provided or randomly generated for new users).
- Emails a new user their credentials with ``--send_password_email``, or by default if the
  `ENABLE_NEW_USER_PASSWORD_EMAIL` Waffle switch is enabled.
- Creates or updates corresponding ``UserProfile`` and ``AccountContact`` records as needed.
- Issues a student a new API key, and emails it to them, when the account is a course's.
- All creation is wrapped in an atomic transaction for integrity.

Usage Example
=============
    python manage.py create_user --account_number=<number> --username=<name> --email=<email> --first_name=<first> --last_name=<last> [--password=<pwd>] [--admin] [--superuser] [--account_admin] [--test] [--keep_existing] [--[no-]send_password_email] [--language=<code>] [--api_key_weeks=<weeks>]
"""

import argparse
import secrets
import string
from typing import Optional
from urllib.parse import urljoin

from django.conf import settings
from django.core.management.base import CommandError
from django.db import transaction
from django.utils import translation
from django.utils.translation import gettext as _

from smarter.apps.core.account.const import DEFAULT_API_KEY_WEEKS
from smarter.apps.core.account.membership import set_account_admin
from smarter.apps.core.account.membership.new_users import (
    UserConflictError,
    matching_user,
)
from smarter.apps.core.account.models import (
    Account,
    AccountContact,
    User,
    UserProfile,
    welcome_email_languages,
)
from smarter.apps.core.infrastructure.services import infrastructure
from smarter.apps.core.platform import services
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django import waffle
from smarter.lib.django.management.base import SmarterCommand
from smarter.lib.django.models.utils import assign_changed_fields
from smarter.lib.django.validators import SmarterValidator
from smarter.lib.typing import SmarterDictType

logger = logging.getSmarterLogger(__name__)


# pylint: disable=E1101
class Command(SmarterCommand):
    """Django manage.py create_user command.

    This command is used to create a new user for an account.
    """

    def get_account(self, account_number: str) -> Account:
        """
        Return the account that the user joins.

        :param account_number: The account's number.
        :returns: The account.
        :raises CommandError: If it doesn't exist.
        """
        try:
            return Account.objects.get(account_number=account_number)
        except Account.DoesNotExist:
            raise CommandError(f"Account with account number {account_number} does not exist.")

    def get_or_create_user(self, username: str, keep_existing: bool) -> tuple[User, bool]:
        """
        Return the user with a username, created if there is none.

        :param username: The username.
        :param keep_existing: Whether an existing user may not be changed.
        :returns: The user, and whether they were created.
        :raises CommandError: If the user can't be created, or exists and may not be changed.
        """
        try:
            user, created = User.objects.get_or_create(username=username)
        # pylint: disable=broad-except
        except Exception as e:
            raise CommandError(f"Error creating user {username}: {str(e)}")
        if keep_existing and not created:
            raise CommandError(f"User {username} already exists.")
        return user, created

    def user_fields(
        self, email: str, first_name: str, last_name: str, is_admin: bool, is_superuser: bool
    ) -> SmarterDictType:
        """
        Return the fields of the user that the command sets.

        ``is_superuser`` is only ever granted: without ``--superuser``, an existing superuser stays one.

        :param email: The email address.
        :param first_name: The first name.
        :param last_name: The last name.
        :param is_admin: Whether the user is an admin.
        :param is_superuser: Whether to make the user a superuser, who is an admin too.
        :returns: The values, by field name.
        """
        fields: SmarterDictType = {
            "is_staff": bool(is_admin or is_superuser),
            "email": email,
            "first_name": first_name,
            "last_name": last_name,
            "is_active": True,
        }
        if is_superuser:
            fields["is_superuser"] = True
        return fields

    def create_user(
        self,
        account_number,
        username,
        email,
        first_name,
        last_name,
        password=None,
        is_admin=False,
        language=None,
        show_password=False,
        is_superuser=False,
        keep_existing=False,
        is_account_admin=False,
        is_test=False,
        send_password_email=None,
        api_key_weeks=DEFAULT_API_KEY_WEEKS,
    ) -> bool:
        """
        Create a new user for the specified account.

        If the user already exists,
        update the user's information. The basic workflow is as follows:

          1. Get the account based on the provided account number. If the account does
              not exist, log a failure and return False.
          2. Attempt to get or create the user based on the provided username. If there
              is an error during user creation, log a failure and return False.
          3. If the user already exists, log a notice that the existing user will be
              updated. Set the user's staff status based on the is_admin flag. Validate
              the provided email address and if it is invalid, log a failure and return
              False. Update the user's email, first name, last name, and active status.
              If a password is provided, set the user's password to the provided
              password. If no password is provided and the user was created, generate a
              random password and set it for the user. The generated password is printed
              only when show_password is True, because this command's output ends up in
              deployment job logs.
              Attempt to save the user and if there is an error during saving, log a
              failure and return False. Log a success message that the user has been
              created or updated.
          4. If the user was created and send_password_email is True, or is None and the
              Waffle switch ENABLE_NEW_USER_PASSWORD_EMAIL is active, attempt to send an
              email to the user with their account credentials. If there is an error during email
              sending, log a failure but do not return False since the user account has
              been created successfully.
          5. Attempt to get or create a UserProfile for the user and account. If there
              is an error during this process, log a failure and return False. The
              profile's language is set to the given language. A new UserProfile adds
              the user to the account's contacts, which sends the welcome email in its
              language. If the UserProfile was created, log a success message.
          6. Attempt to get an AccountContact for the account and email. If it exists,
              update the first name and last name and save it. If it does not exist,
              create a new AccountContact, which sends it the welcome email in the
              user's language. If there is an error during this process, log a failure
              and return False.
          7. If the account is a course's, issue the user a new API key, which replaces
              the one they had in the account, and email it to them once the transaction
              commits.
          8. If all steps are successful, log a success message that the create_user
              command completed successfully and return True.

        :param str account_number: The account number of the account to which the user belongs.
        :param str username: The username for the new user.
        :param str email: The email address for the new user.
        :param str first_name: The first name of the new user.
        :param str last_name: The last name of the new user.
        :param str password: The password for the new user. If not provided, a random password will be generated. Defaults to None.
        :param bool is_admin: Whether the new user should be an admin. Defaults to False.
        :param bool show_password: Whether to print a generated password. Defaults to False, because the
            command's output usually ends up in logs.
        :param str language: The user's preferred language, one of ``settings.LANGUAGES``, e.g. ``es``,
            in which the password and welcome emails are written. Defaults to None: English for a new
            user, and an existing user's preference is kept.
        :param bool is_superuser: Whether to make the user a superuser, who is an admin too. Defaults to False,
            which leaves an existing superuser as they are.
        :param bool keep_existing: Whether to fail, rather than update the user, if the username exists.
            Defaults to False.
        :param bool is_account_admin: Whether to make the user an administrator of this account only.
        :param bool is_test: Whether a new profile is a test's, and so the user is sent no emails.
        :param bool send_password_email: Whether to email a new user their password. Defaults to None: whether the
            ENABLE_NEW_USER_PASSWORD_EMAIL switch is active.
        :param int api_key_weeks: How many weeks a student's API key works.
        :returns: True if the user was created or updated successfully.
        :rtype: bool
        :raises CommandError: if the account doesn't exist, the email address is invalid, or the user,
            its profile or its account contact can't be saved. The transaction is rolled back.
        """
        account: Account
        user: User
        created: bool

        account = self.get_account(account_number)
        user, created = self.get_or_create_user(username, keep_existing)

        if not SmarterValidator.is_valid_email(email):
            raise CommandError(f"Invalid email address: {email}")

        # an existing user is saved only when something changed: initialize_platform runs this on
        # every deploy, and saving an unchanged row sends post_save to every receiver. A password
        # is compared, not set, because set_password() writes a new salted hash every time.
        changed = assign_changed_fields(
            user,
            self.user_fields(email, first_name, last_name, is_admin, is_superuser),
        )
        password = self._assign_password(user, username, password, created, show_password, changed)
        self._save_user(user, username, email, created, changed)

        if send_password_email is None:
            send_password_email = waffle.switch_is_active(waffle.SmarterWaffleSwitches.ENABLE_NEW_USER_PASSWORD_EMAIL)
        # an existing user is never emailed their password.
        send_password_email = bool(created and send_password_email)
        if send_password_email:
            self._send_password_email(user, username, email, password, language, is_test)
        elif created:
            self.stdout.write(
                self.style.WARNING(
                    f"Not sending user {username} their password: neither --send_password_email nor the Waffle switch "
                    "ENABLE_NEW_USER_PASSWORD_EMAIL asks for it."
                )
            )

        self.join_account(
            account,
            user,
            first_name,
            last_name,
            is_admin=any((is_admin, is_superuser, is_account_admin)),
            language=language,
            is_test=is_test,
            password_emailed=send_password_email,
            api_key_weeks=api_key_weeks,
        )

        self.handle_completed_success()
        return True

    def _assign_password(
        self,
        user: User,
        username: str,
        password: Optional[str],
        created: bool,
        show_password: bool,
        changed: list[str],
    ) -> Optional[str]:
        """
        Set the user's password: the given one if it differs, or a random one for a new user without one.

        A password is compared, not set, because set_password() writes a new salted hash every time.
        When the password is set, ``"password"`` is appended to ``changed``.

        :param user: The user.
        :param username: The username, for the command's output.
        :param password: The password to set, or None.
        :param created: Whether the user was just created.
        :param show_password: Whether to print a generated password.
        :param changed: The names of the user's changed fields, which this appends to.
        :returns: The password to email the user: the given one, or the generated one.
        """
        if password and (created or not user.check_password(password)):
            user.set_password(password)
            changed.append("password")
        elif created:
            # Generate a random password
            alphabet = string.ascii_letters + string.digits + string.punctuation
            generated_password = "".join(secrets.choice(alphabet) for _ in range(12))
            user.set_password(generated_password)
            changed.append("password")
            password = generated_password  # Set password to generated password for email
            # the password is printed only on request: this command's output usually ends up in
            # deployment job logs.
            if show_password:
                self.stdout.write(self.style.SUCCESS(f"Password for user {username} has been set to {password}"))
            else:
                self.stdout.write(
                    self.style.SUCCESS(
                        f"Generated a random password for user {username}. It is sent in the new user email, "
                        "when that is enabled. To see it, run this command with --show_password, or set "
                        f"another with: manage.py changepassword {username}"
                    )
                )
        return password

    def _save_user(self, user: User, username: str, email: str, created: bool, changed: list[str]) -> None:
        """
        Save the user if it is new or something changed, and say which.

        :param user: The user.
        :param username: The username, for the command's output.
        :param email: The email address, for the command's output.
        :param created: Whether the user was just created.
        :param changed: The names of the user's changed fields.
        :raises CommandError: If the user can't be saved.
        """
        if created or changed:
            try:
                user.save()
            # pylint: disable=broad-except
            except Exception as e:
                raise CommandError(f"Error saving user {username}: {str(e)}")
            self.stdout.write(f"User {username} {email} has been {'created' if created else 'updated'}.")
        else:
            self.stdout.write(f"User {username} {email} already exists, unchanged.")

    # pylint: disable=too-many-arguments
    def _send_password_email(
        self,
        user: User,
        username: str,
        email: str,
        password: Optional[str],
        language: Optional[str],
        is_test: bool,
    ) -> None:
        """
        Email a new user their credentials, in their language.

        A failure is reported, not raised.

        :param user: The user.
        :param username: The username.
        :param email: The email address.
        :param password: The user's password.
        :param language: The user's preferred language, or None for the platform's default.
        :param is_test: Whether the user is a test's, whose email is sent quietly.
        """
        # Send email to user, in the language of the welcome email.
        login_url = urljoin(smarter_settings.environment_url, "login")
        with translation.override(language or settings.LANGUAGE_CODE):
            subject = _("Your Smarter user account has been created")
            # Translators: a plain-text email. Keep the line breaks, and the values after each colon.
            body = _(
                "Your Smarter user account has been created. Do not share your account credentials with anyone.\n"
                "\n"
                "Url: %(login_url)s\n"
                "Username: %(username)s\n"
                "Email: %(email)s\n"
                "Password: %(password)s\n"
            ) % {"login_url": login_url, "username": username, "email": email, "password": password}
        try:
            # the email has the user's password, so the admin gets no blind copy.
            infrastructure.email.send_email(
                subject=subject,
                to=email,
                body=body,
                html=False,
                quiet=is_test,
                bcc_admin=False,
            )
        # pylint: disable=broad-except
        except Exception as e:
            logger.warning("could not send the password email to user %s: %s", user.pk, type(e).__name__)
            self.stderr.write(
                self.style.WARNING(
                    f"Could not send the password email to user {username} at {email}: {e}. "
                    "The user account has been created, but the user may not have received their password."
                )
            )

    # pylint: disable=too-many-arguments
    def join_account(
        self,
        account: Account,
        user: User,
        first_name: str,
        last_name: str,
        *,
        is_admin: bool = False,
        language: Optional[str] = None,
        is_test: bool = False,
        password_emailed: bool = False,
        api_key_weeks: int = DEFAULT_API_KEY_WEEKS,
    ) -> None:
        """
        Add a user to an account: their AccountContact, which is sent the welcome email, and their UserProfile.

        A student is issued an API key too.

        :param account: The account.
        :param user: The user.
        :param first_name: The contact's first name.
        :param last_name: The contact's last name.
        :param is_admin: Whether the user administers the account.
        :param language: The user's preferred language. None is English for a new profile, and keeps an existing one's.
        :param is_test: Whether a new profile is a test's. An existing one is left as it is.
        :param password_emailed: Whether the user is emailed their password, which the welcome email then says.
        :param api_key_weeks: How many weeks a student's API key works.
        :raises CommandError: If the profile or the contact can't be saved.
        """
        # the contact comes first: a new profile without one creates it, and that welcome email would go by the
        # platform's switch. See UserProfile.add_to_account_contacts(), which finds this contact by these values.
        contact = AccountContact(
            account=account,
            email=user.email,
            first_name=first_name or "account",
            last_name=last_name or "contact",
            is_test=is_test,
        )
        api_key_emailed = account.has_students and not is_test
        self.save_contact(contact, language, password_emailed, api_key_emailed)
        try:
            user_profile, created = UserProfile.objects.get_or_create(
                user=user,
                account=account,
                defaults={"language": language or settings.LANGUAGE_CODE, "is_test": is_test},
            )
            if language and user_profile.language != language:
                user_profile.language = language
                user_profile.save()
            # an admin administers this account: UserProfile.is_account_admin, as well as is_staff.
            set_account_admin(user_profile, bool(is_admin))
        # pylint: disable=broad-except
        except Exception as e:
            raise CommandError(f"Error creating user profile for user {user.username}: {str(e)}")

        if created:
            self.stdout.write(
                f"User profile created for {user_profile.user.username} {user_profile.user.email}, account {user_profile.account.account_number} {user_profile.account.company_name}."
            )
        self.issue_api_key(user_profile, api_key_weeks)

    def issue_api_key(self, user_profile: UserProfile, weeks: int) -> None:
        """
        Issue a student a new API key, which is emailed to them.

        Nobody else gets one, nor does a test's user.

        The key is never printed: the email is the only place that it is.

        :param user_profile: The user's profile in the account.
        :param weeks: How many weeks the key works.
        """
        if not user_profile.account.has_students:
            return
        if user_profile.is_test:
            return
        # the API key app, which is built on this one, issues the key: see smarter.apps.core.platform.services.
        api_key = services.issue_student_api_key(user_profile, weeks)
        self.stdout.write(
            f"Emailing user {user_profile.user.username} a new API key, {api_key.key_id}, which expires on "
            f"{api_key.expiry:%Y-%m-%d}. It replaces any other that they had in this account."
        )

    def save_contact(
        self, contact: AccountContact, language: Optional[str], password_emailed: bool, api_key_emailed: bool = False
    ) -> None:
        """
        Name a user's contact in an account, creating it if the account has none for their email address.

        :param contact: The contact, unsaved, with the names that an existing one gets.
        :param language: The language of a new contact's welcome email, or None for the platform's.
        :param password_emailed: Whether a new contact's welcome email says that their password is emailed separately.
        :param api_key_emailed: Whether it says that an API key is emailed separately.
        :raises CommandError: If the contact can't be saved.
        """
        try:
            existing = AccountContact.objects.get(account=contact.account, email=contact.email)
            names = {"first_name": contact.first_name, "last_name": contact.last_name}
            if assign_changed_fields(existing, names):
                existing.save()
        except AccountContact.DoesNotExist:
            try:
                contact.save(language=language, password_emailed=password_emailed, api_key_emailed=api_key_emailed)
                self.stdout.write(
                    f"Account contact created for {contact}, account {contact.account.account_number} {contact.account.company_name}."
                )
            # pylint: disable=broad-except
            except Exception as e:
                raise CommandError(f"Error creating account contact {contact}: {str(e)}")
        # pylint: disable=broad-except
        except Exception as e:
            raise CommandError(f"Error creating account contact {contact}: {str(e)}")

    def join_existing_user(
        self,
        account_number: str,
        user: User,
        is_account_admin: bool = False,
        is_test: bool = False,
        api_key_weeks: int = DEFAULT_API_KEY_WEEKS,
    ) -> bool:
        """
        Add an existing user to an account, and change nothing else about them.

        Their name, email address, password and role stay as they are. They are welcomed to the account in the
        language of their newest profile. A user who already belongs to the account is left alone,
        except that a student is issued a new API key.

        :param account_number: The account's number.
        :param user: The user.
        :param is_account_admin: Whether they administer this account. It changes nothing in their others.
        :param is_test: Whether their profile in this account is a test's.
        :param api_key_weeks: How many weeks a student's API key works.
        :returns: True.
        :raises CommandError: If the account doesn't exist, or the user is inactive, or can't be added.
        """
        account = self.get_account(account_number)
        if not user.is_active:
            raise CommandError(f"User {user.username} is inactive.")
        profiles = UserProfile.objects.filter(user=user)
        member_profile = profiles.filter(account=account).first()
        if member_profile is not None:
            self.issue_api_key(member_profile, api_key_weeks)
            self.stdout.write(f"User {user.username} already belongs to account {account_number}, unchanged.")
            return True
        newest_profile = profiles.order_by("-pk").first()
        language = newest_profile.language if newest_profile else None
        self.join_account(
            account,
            user,
            user.first_name,
            user.last_name,
            is_admin=is_account_admin,
            language=language,
            is_test=is_test,
            api_key_weeks=api_key_weeks,
        )
        self.handle_completed_success()
        return True

    def add_arguments(self, parser):
        """Add arguments to the command."""
        parser.add_argument(
            "--account_number", type=str, required=True, help="The Smarter account number to which the user belongs"
        )
        parser.add_argument("--username", type=str, required=True, help="The username for the new user")
        parser.add_argument("--email", type=str, required=True, help="The email address for the new user")
        parser.add_argument("--first_name", type=str, required=True, help="The first name of the new user")
        parser.add_argument("--last_name", type=str, required=True, help="The last name of the new user")
        parser.add_argument("--password", type=str, help="The password for the new user")
        parser.add_argument(
            "--admin", action="store_true", default=False, help="True if the new user is an admin, False otherwise."
        )
        parser.add_argument(
            "--superuser",
            action="store_true",
            default=False,
            help="Make the user a superuser, who may read and manage every account, and is an admin too.",
        )
        parser.add_argument(
            "--account_admin",
            action="store_true",
            default=False,
            help="Make the user an administrator of this account only, without access to the Django admin site.",
        )
        parser.add_argument(
            "--test",
            action="store_true",
            default=False,
            help="Mark a new profile as a test's: no emails, and deleted when the platform's unit tests run.",
        )
        parser.add_argument(
            "--keep_existing",
            action="store_true",
            default=False,
            help="Never change an existing user: only add one who has both the username and the email address to the "
            "account, and fail when another user has either.",
        )
        parser.add_argument(
            "--send_password_email",
            action=argparse.BooleanOptionalAction,
            default=None,
            help="Whether to email a new user their password. Default: the enable_new_user_password_email switch.",
        )
        parser.add_argument(
            "--language",
            type=str,
            choices=welcome_email_languages(),
            help="The user's preferred language, for the password and welcome emails. Default: English",
        )
        parser.add_argument(
            "--api_key_weeks",
            type=int,
            default=DEFAULT_API_KEY_WEEKS,
            help="How many weeks a student's API key works, in an account that has students. Default: %(default)s",
        )
        parser.add_argument(
            "--show_password",
            action="store_true",
            default=False,
            help="Print the generated password of a new user. Off by default, since the output may be logged.",
        )

    def handle(self, *args, **options):
        """Create the user."""
        self.handle_begin()

        account_number = options["account_number"]
        username = options["username"]
        email = options["email"]
        first_name = options["first_name"]
        last_name = options["last_name"]
        password = options["password"]
        is_admin = options["admin"]
        language = options.get("language")
        show_password = options.get("show_password", False)
        keep_existing = options.get("keep_existing", False)
        is_account_admin = options.get("account_admin", False)
        is_test = options.get("test", False)
        api_key_weeks = options.get("api_key_weeks", DEFAULT_API_KEY_WEEKS)
        existing_user: Optional[User] = None
        retval = False

        if api_key_weeks < 1:
            raise CommandError("--api_key_weeks must be 1 or more.")

        if keep_existing:
            try:
                existing_user = matching_user(username, email)
            except UserConflictError as e:
                raise CommandError(f"Could not create the user {username}. {e}")

        with transaction.atomic():
            if existing_user is not None:
                self.join_existing_user(account_number, existing_user, is_account_admin, is_test, api_key_weeks)
                return
            retval = self.create_user(
                account_number=account_number,
                username=username,
                email=email,
                first_name=first_name,
                last_name=last_name,
                password=password,
                is_admin=is_admin,
                language=language,
                show_password=show_password,
                is_superuser=options.get("superuser", False),
                keep_existing=keep_existing,
                is_account_admin=is_account_admin,
                is_test=is_test,
                send_password_email=options.get("send_password_email"),
                api_key_weeks=api_key_weeks,
            )

        if not retval:
            raise CommandError(f"Could not create the user {username}.")
