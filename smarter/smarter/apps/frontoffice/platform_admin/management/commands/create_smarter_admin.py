"""
The ``create_smarter_admin`` command, which creates the Smarter account, its superuser and the superuser's API key.

``initialize_platform`` runs it before every other step, because the Smarter admin owns the platform's own resources. It
runs on every deployment, so it changes only what is missing or different.

.. code-block:: console

    python manage.py create_smarter_admin --username admin --email admin@example.com
"""

import secrets
import string
from urllib.parse import urljoin

from smarter.apps.core.account.models import Account, AccountContact, User, UserProfile
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.apps.core.infrastructure.services import infrastructure
from smarter.common.conf import smarter_settings
from smarter.common.const import SMARTER_ACCOUNT_NUMBER, SMARTER_ADMIN_ACCOUNT_NAME
from smarter.lib.django.management.base import SmarterCommand
from smarter.lib.django.models.utils import assign_changed_fields


# pylint: disable=E1101
class Command(SmarterCommand):
    """
    Create the Smarter account, its superuser and the superuser's API key, or update them.

    - **The account** is the platform's own, :data:`~smarter.common.const.SMARTER_ACCOUNT_NUMBER`. Its name, address,
      time zone and currency are copied from the ``platform_branding_*`` settings.
    - **The superuser** gets the password only when the command creates them. An existing user keeps theirs.
    - **The API key** is created if the superuser has none, and emailed to them. Its value is never printed or logged,
      and can't be recovered. If the email can't be sent, create another key with ``manage.py create_api_key``.
    """

    def add_arguments(self, parser):
        """
        Add the ``--username``, ``--email`` and ``--password`` options.

        :param parser: The command's parser.
        """
        parser.add_argument("-u", "--username", type=str, help="The username for the new superuser")
        parser.add_argument("-e", "--email", type=str, help="The email address for the new superuser")
        parser.add_argument("-p", "--password", type=str, help="The password for the new superuser")

    def email_api_key(self, user: User, auth_token: SmarterAuthToken, token_key: str) -> bool:
        """
        Email the value of a new API key to its owner.

        The value is only in this email: Smarter stores its hash, and never prints or logs it. The platform's admin gets
        no blind copy, because the email contains a secret.

        :param user: The key's owner, who receives the email.
        :param auth_token: The new API key.
        :param token_key: The key's value.
        :returns: True if the email was sent.
        """
        body = (
            "An API key has been created for your Smarter admin user. It is shown only in this email, and "
            "can't be recovered, so store it in a password manager or a secret store, and delete this email.\n"
            "\n"
            f"Url: {urljoin(smarter_settings.environment_url, 'login')}\n"
            f"Username: {user.username}\n"
            f"API key name: {auth_token.name}\n"
            f"API key id: {auth_token.key_id}\n"
            f"API key: {token_key}\n"
        )
        return infrastructure.email.send_email(
            subject="Your Smarter admin API key",
            to=user.email,
            body=body,
            html=False,
            bcc_admin=False,
        )

    def handle(self, *args, **options):
        """
        Create or update the account, the superuser, their profile, the account's primary contact and the API key.

        :param args: Unused.
        :param options: The command's options. The defaults are ``smarter_settings.platform_admin_username`` for the
            username, ``<username>@<root api domain>`` for the email address, and a random password.
        """
        self.handle_begin()

        username = options["username"] or smarter_settings.platform_admin_username
        email = options["email"] or f"{username}@{smarter_settings.root_api_domain}"
        password = options["password"]

        account, created = Account.objects.get_or_create(
            account_number=SMARTER_ACCOUNT_NUMBER,
        )
        # saved only when something changed: this runs on every deploy, and saving an unchanged
        # row sends post_save to every receiver and invalidates the account's caches.
        account_changed = assign_changed_fields(
            account,
            {
                "name": SMARTER_ADMIN_ACCOUNT_NAME,
                "description": f"automatically-generated {smarter_settings.platform_name} Admin account",
                "company_name": smarter_settings.platform_branding_corporate_name,
                "is_default_account": True,
                "phone_number": smarter_settings.platform_branding_support_phone_number,
                "address1": smarter_settings.platform_branding_address1,
                "address2": smarter_settings.platform_branding_address2,
                "city": smarter_settings.platform_branding_city,
                "state": smarter_settings.platform_branding_state,
                "postal_code": smarter_settings.platform_branding_postal_code,
                "country": smarter_settings.platform_branding_country,
                "timezone": smarter_settings.platform_branding_timezone,
                "currency": smarter_settings.platform_branding_currency,
            },
        )
        if created or account_changed:
            account.save()

        if created:
            self.stdout.write(f"Created account: {account.account_number} {account.company_name}")

        # Create the user as a superuser: the User post_save receiver looks up the admin user,
        # which must be a superuser, as soon as the row is inserted.
        user, created = User.objects.get_or_create(
            username=username, defaults={"is_superuser": True, "is_staff": True, "is_active": True}
        )
        if assign_changed_fields(user, {"email": email, "is_superuser": True, "is_staff": True, "is_active": True}):
            user.save()
        if created:
            if not password:
                password_length = 16
                alphabet = string.ascii_letters + string.digits + string.punctuation
                password = "".join(secrets.choice(alphabet) for _ in range(password_length))

            user.set_password(password)
            user.save()

            self.stdout.write(f"Created superuser {username} {email}.")
        else:
            self.stdout.write(f"User {username} already exists.")
        user_profile, created = UserProfile.objects.get_or_create(user=user, account=account)
        if created:
            self.stdout.write(
                f"Created user profile for {user_profile.user.username} {user_profile.user.email}, account {user_profile.account}"
            )
        else:
            self.stdout.write(f"User profile already exists for {user_profile.user}, account {user_profile.account}")
        UserProfile.get_cached_object(invalidate=True, pk=user_profile.pk)  # prime the cache

        account_contact, created = AccountContact.objects.get_or_create(
            account=account,
            is_primary=True,
        )
        if created:
            account_contact.first_name = "Smarter"
            account_contact.last_name = "Admin"
            account_contact.email = smarter_settings.platform_branding_support_email
            account_contact.phone = smarter_settings.platform_branding_support_phone_number
            account_contact.save()
            self.stdout.write(
                f"Created account contact for {account_contact.first_name} {account_contact.last_name}, account {account_contact.account.account_number} {account_contact.account.company_name}"
            )

        # ensure that the Smarter admin user has at least one auth token (api key)
        # not cached: a cached result from before this command created a key would still be empty.
        if not SmarterAuthToken.objects.filter(user=user).exists():
            auth_token, token_key = SmarterAuthToken.objects.create(
                user_profile=user_profile, name="smarter_admin_key", user=user, description="created by manage.py"
            )  # type: ignore[assignment]
            if self.email_api_key(user=user, auth_token=auth_token, token_key=token_key):
                self.stdout.write(f"Created API key {auth_token.name}, and emailed it to {user.email}.")
            else:
                self.stderr.write(
                    self.style.WARNING(
                        f"Created API key {auth_token.name}, but could not email it to {user.email}. Its value can't "
                        f"be recovered. Once email works, run: manage.py create_api_key --username {user.username}"
                    )
                )
        self.handle_completed_success()
