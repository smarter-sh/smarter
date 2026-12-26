"""
The ``create_user`` command: creates a user in an account, or updates an existing user.

A person can use Smarter only as a user who belongs to at least one account. This command creates everything that such a
person needs, in one transaction: the ``User``, their :class:`~smarter.apps.core.account.models.UserProfile` in the
account, and their :class:`~smarter.apps.core.account.models.AccountContact`, which sends them the welcome email.
Operators run it by hand, ``manage.py initialize_platform`` runs it on every deployment, and the web console's Add New
User page runs it with ``--keep_existing``.

**Command line**

::

    python manage.py create_user --account_number=<number> --username=<username> --email=<email>
        --first_name=<name> --last_name=<name> [--password=<password>] [--show_password]
        [--admin] [--superuser] [--account_admin] [--test] [--keep_existing]
        [--send_password_email | --no-send_password_email] [--language=<code>] [--api_key_weeks=<weeks>]

Required:

- ``--account_number``: the number of the account to which the user will belong.
- ``--username``: the username.
- ``--email``: the email address.
- ``--first_name`` and ``--last_name``: the user's name.

Optional:

- ``--password``: the password. If it is omitted, a new user receives a random password, and the password of an existing
  user doesn't change.
- ``--show_password``: print a generated password. By default it isn't printed, because the output of the command may be
  logged.
- ``--admin``: give the user access to the Django admin site, and make them an administrator of the account. Without
  ``--admin`` or ``--superuser``, an existing user loses their access to the Django admin site.
- ``--superuser``: make the user a superuser, who may read and manage every account. It includes ``--admin``.
- ``--account_admin``: make the user an administrator of this account only. Unlike ``--admin``, it doesn't give access
  to the Django admin site, and no rights in the user's other accounts.
- ``--test``: mark the user's new profile in the account as belonging to a test. Such a user receives no emails, is
  omitted from the progress reports, and is deleted when the platform's unit tests run on this database.
- ``--keep_existing``: never change an existing user. A user who has both the username and the email address is only
  added to the account. If a different user has either of them, the command fails.
- ``--send_password_email`` or ``--no-send_password_email``: whether to email a new user their password. The default is
  the platform's ``enable_new_user_password_email`` Waffle switch.
- ``--language``: the user's preferred language, one of the codes of ``settings.LANGUAGES``, such as ``es``. It is
  stored as ``UserProfile.language``, and the password email and the welcome email are written in it. By default, a new
  user's language is English, and an existing user's is unchanged.
- ``--api_key_weeks``: the number of weeks for which a student's API key is valid.

**Students**

Every user of an account with ``Account.has_students`` is a student, except a test user. Each time the command runs for
a student, it emails them a new API key, with the instructions for the ``smarter`` command-line interface. The new key
replaces the one that the student had in the account.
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
    """
    Implements ``manage.py create_user``, which creates or updates a user.

    :meth:`handle` runs one of two workflows, each in a transaction:

    - :meth:`create_user` creates the user, or updates the existing user with the username.
    - :meth:`join_existing_user` adds an existing user to another account without changing them. It is used if
      ``--keep_existing`` is given and the user exists.

    Both call :meth:`join_account`, which creates the contact and the profile, and issues a student's API key. The
    output never contains the API key, and contains a generated password only if ``--show_password`` is given, because
    the command's output usually ends up in the logs of a deployment.
    """

    def get_account(self, account_number: str) -> Account:
        """
        Return the account that the user joins.

        :param account_number: The account's number.
        :returns: The account.
        :raises CommandError: If the account does not exist.
        """
        try:
            return Account.objects.get(account_number=account_number)
        except Account.DoesNotExist:
            raise CommandError(f"Account with account number {account_number} does not exist.")

    def get_or_create_user(self, username: str, keep_existing: bool) -> tuple[User, bool]:
        """
        Return the user with a username, creating the user if necessary.

        :param username: The username.
        :param keep_existing: Whether to fail if the user already exists.
        :returns: The user, and whether they were created.
        :raises CommandError: If the user cannot be created, or already exists and ``keep_existing`` is True.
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

        The command grants ``is_superuser`` but never revokes it, so an existing superuser remains one without
        ``--superuser``. It does set ``is_staff`` to False if neither ``is_admin`` nor ``is_superuser`` is True.

        :param email: The email address.
        :param first_name: The first name.
        :param last_name: The last name.
        :param is_admin: Whether the user may use the Django admin site.
        :param is_superuser: Whether to make the user a superuser, which includes ``is_admin``.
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
        Create a user in an account, or update the existing user with the username.

        The caller must run this method in a transaction, so that a failure leaves no partial user. The steps are:

        1. Find the account, and find or create the user.
        2. Validate the email address, and assign the user's fields and password. A new user without a password receives
           a random one.
        3. Save the user, if anything changed.
        4. Email a new user their password, if requested. A failure to send the email is reported, but does not fail the
           command, because the user has been created.
        5. Add the user to the account with :meth:`join_account`, which sends the welcome email to a new contact, and
           issues a student's API key.

        :param account_number: The number of the account that the user joins.
        :param username: The username.
        :param email: The email address.
        :param first_name: The first name.
        :param last_name: The last name.
        :param password: The password, or None to generate one for a new user, and to keep that of an existing user.
        :param is_admin: Whether the user may use the Django admin site, and administers the account.
        :param language: The user's preferred language, one of the codes of ``settings.LANGUAGES``, in which the emails
            are written. None means English for a new user, and keeps the preference of an existing one.
        :param show_password: Whether to print a generated password. The command's output usually ends up in logs.
        :param is_superuser: Whether to make the user a superuser, which includes ``is_admin``. False does not demote an
            existing superuser.
        :param keep_existing: Whether to fail if the username exists, instead of updating the user.
        :param is_account_admin: Whether to make the user an administrator of this account only.
        :param is_test: Whether a new profile belongs to a test, whose user receives no emails.
        :param send_password_email: Whether to email a new user their password, or None to follow the
            ``ENABLE_NEW_USER_PASSWORD_EMAIL`` Waffle switch.
        :param api_key_weeks: The number of weeks for which a student's API key is valid.
        :returns: True. Every failure raises an exception.
        :raises CommandError: If the account does not exist, the email address is invalid, or the user, the profile or
            the contact cannot be saved.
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
        Set the user's password, if it differs from the current one or the user is new.

        The method compares the given password with the current one before it sets it, because ``set_password()``
        creates a new salted hash every time, and the user would be saved on every run. If it sets the password, it
        appends ``"password"`` to ``changed``. It doesn't save the user.

        :param user: The user.
        :param username: The username, for the command's output.
        :param password: The password, or None to generate one for a new user.
        :param created: Whether the user was just created.
        :param show_password: Whether to print a generated password.
        :param changed: The names of the user's changed fields, which this may modify.
        :returns: The password to email to the user: the given or the generated one. None for an existing user without a
            given password.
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
        Save the user if they are new or have changed, and print the outcome.

        :param user: The user.
        :param username: The username, for the command's output.
        :param email: The email address, for the command's output.
        :param created: Whether the user was just created.
        :param changed: The names of the user's changed fields.
        :raises CommandError: If the user cannot be saved.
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
        Email a new user their username and password, in their preferred language.

        If the email cannot be sent, the method prints a warning instead of raising an exception. The administrator
        receives no blind copy, because the email contains the password.

        :param user: The user.
        :param username: The username.
        :param email: The email address.
        :param password: The user's password.
        :param language: The user's preferred language, or None for the platform's default.
        :param is_test: Whether the user belongs to a test, in which case the email service is called with ``quiet``.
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
        Add a user to an account, by creating their contact and their profile.

        Saving a new :class:`~smarter.apps.core.account.models.AccountContact` sends the welcome email. A student is
        also issued an API key (:meth:`issue_api_key`).

        :param account: The account.
        :param user: The user, who must be saved.
        :param first_name: The contact's first name.
        :param last_name: The contact's last name.
        :param is_admin: Whether the user administers the account.
        :param language: The user's preferred language. None means English for a new profile, and keeps the preference
            of an existing one.
        :param is_test: Whether a new profile belongs to a test. An existing profile is not changed.
        :param password_emailed: Whether the user is emailed their password separately, which the welcome email then
            mentions.
        :param api_key_weeks: The number of weeks for which a student's API key is valid.
        :raises CommandError: If the profile or the contact cannot be saved.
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

        The method does nothing for a user of an account without students, or for a test user. The output contains the
        key's id and expiry date, but never the key itself, which only the email contains.

        :param user_profile: The user's profile in the account.
        :param weeks: The number of weeks for which the key is valid.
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
        Create a user's contact in an account, or update the name of the existing contact with the email address.

        :param contact: An unsaved contact, with the email address, and the names that an existing contact receives.
        :param language: The language of the welcome email that a new contact is sent, or None for the default.
        :param password_emailed: Whether the welcome email mentions that the password is emailed separately.
        :param api_key_emailed: Whether the welcome email mentions that an API key is emailed separately.
        :raises CommandError: If the contact cannot be saved.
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
        Add an existing user to an account, without changing the user.

        The user's name, email address, password and role stay the same. A new contact is sent the welcome email in the
        language of the user's newest profile. If the user already belongs to the account, nothing changes, except that
        a student is issued a new API key.

        :param account_number: The number of the account.
        :param user: The user.
        :param is_account_admin: Whether the user administers this account. It has no effect on the user's other
            accounts.
        :param is_test: Whether the user's profile in this account belongs to a test.
        :param api_key_weeks: The number of weeks for which a student's API key is valid.
        :returns: True. Every failure raises an exception.
        :raises CommandError: If the account does not exist, or the user is inactive or cannot be added.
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
        """
        Define the command's options.

        :param parser: The command's argument parser.
        """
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
        """
        Create, update or add the user, in one transaction.

        :param args: Unused.
        :param options: The parsed command-line options.
        :raises CommandError: If an option is invalid, the username or the email address belongs to a different user and
            ``--keep_existing`` is given, or the user cannot be saved.
        """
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
