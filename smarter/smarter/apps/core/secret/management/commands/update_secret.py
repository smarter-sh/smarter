"""
The ``update_secret`` command: an operator replaces the value of a stored credential.

Passwords and API keys change. An LLM provider revokes a key, or a company's policy requires a new database password
every few months. The owner of the Secret normally applies its manifest with the new value. This command is for an
operator with access to the server, who can do it for the owner without a manifest.

Usage::

    python manage.py update_secret --name <secret name> --username <username> [--value <value>]

**How it works**

For example, the owner of ``crm_api_key`` has received a new key:

1. The operator runs the command without ``--value``, and enters the key when the command asks for it. What the
   operator types isn't displayed.
2. The command encrypts the key, and saves it to the Secret. The Secret's name, description and expiration date stay
   the same.
3. Every resource that refers to the Secret uses the new key, because it refers to the Secret and has no copy of the
   value.

**Rules**

- The Secret must exist, and belong to ``--username``. The command doesn't create one.
- A value that is passed with ``--value`` is recorded in the shell's history. Omit the option.

:mod:`~smarter.apps.core.secret.management.commands.get_secret` prints a value.
"""

import getpass

from django.core.management.base import CommandError

from smarter.apps.core.secret.models import Secret, User, UserProfile
from smarter.lib.django.management.base import SmarterCommand


# pylint: disable=E1101
class Command(SmarterCommand):
    """
    Encrypts a new value, and saves it to an existing Secret of a user.

    **Parameters**

    - ``--name``: the name of the Secret, such as ``crm_api_key``. Required.
    - ``--username``: the user who owns the Secret. Required.
    - ``--value``: the new value. If it is omitted, the command asks for it without displaying it, which is safer.

    The command exits with status 1 if ``--name`` or ``--username`` is missing, if the user or the Secret doesn't exist,
    or if the Secret can't be saved.
    """

    def add_arguments(self, parser):
        """
        Add the ``--name``, ``--username`` and ``--value`` options.

        :param parser: The command's argument parser.
        """
        parser.add_argument(
            "--name",
            type=str,
            help="The name of the Smarter Secret to update. This is the name of the Secret, not the key.",
        )
        parser.add_argument(
            "--username",
            type=str,
            help="The user who owns the Secret.",
        )
        parser.add_argument(
            "--value", type=str, help="The value to encrypt and persist. If not provided, you will be prompted."
        )

    def handle(self, *args, **options):
        """
        Encrypt the new value, and save it to the Secret.

        **Side effects:** saving sends the ``secret_edited`` signal, which is logged without the value.

        :param args: Positional arguments (unused).
        :param options: The parsed options: ``name``, ``username`` and ``value``.
        :raises CommandError: If an option or the user's profile is missing.
        :raises SystemExit: With status 1, if the user or the Secret does not exist, or the Secret cannot be saved.
        :raises SmarterValueError: If the new value is empty.
        """
        self.handle_begin()

        name = options.get("name")
        if not name:
            raise CommandError("You must provide a name for the Secret")
        username = options.get("username")
        if not username:
            raise CommandError("No username provided. You must provide --username.")
        value = options.get("value")
        if not value:
            value = getpass.getpass(f"Provide the value for Secret {name} owned by user {username}: ")
        value = Secret.encrypt(value)

        try:
            user = User.objects.get(username=username)
        except User.DoesNotExist as e:
            self.handle_completed_failure(e, msg=f"User '{username}' does not exist.")
            return

        user_profile = UserProfile.get_cached_object(user=user)
        if not user_profile:
            raise CommandError(f"User profile for '{username}' does not exist.")

        try:
            secret = Secret.objects.get(name=name, user_profile=user_profile)
            secret.encrypted_value = value
            secret.save()
        except Secret.DoesNotExist as e:
            self.handle_completed_failure(e, msg=f"Secret '{name}' does not exist for user '{username}'.")
            return
        # pylint: disable=W0718
        except Exception as e:
            self.handle_completed_failure(e)
            return

        self.handle_completed_success()
