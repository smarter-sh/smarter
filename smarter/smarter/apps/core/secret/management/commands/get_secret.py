"""
The ``get_secret`` command: an operator reads the value of a stored credential.

An application fails to sign in to a database, and the operator suspects that the stored password is wrong. The web
console and ``smarter describe`` show only the last characters of a value. This command, which requires access to the
server, prints all of it, so that the operator can compare it with the correct one.

Usage::

    python manage.py get_secret --name <secret name> --username <username>

**How it works**

The command looks for a Secret of that name among those that ``--username`` may read, and prints its decrypted value.
A user may read their own Secrets, an administrator also the shared ones of the account, and a superuser all of them.
See :class:`~smarter.apps.core.secret.models.SecretQuerySet`. If a superuser may read several Secrets of the same
name, the command prints one of them, and doesn't say whose it is.

**Security**

- The value is written to the standard output in plain text. Use the command only where nobody else can see the
  console, and where its output isn't recorded.
- Reading the value sends the ``secret_accessed`` signal, which is logged. The Secret's ``last_accessed`` doesn't
  change.

:mod:`~smarter.apps.core.secret.management.commands.update_secret` replaces a value.
"""

from smarter.apps.core.secret.models import Secret, User, UserProfile
from smarter.lib.django.management.base import SmarterCommand


# pylint: disable=E1101
class Command(SmarterCommand):
    """
    Prints the decrypted value of a Secret, for an operator who has to check a credential.

    **Parameters**

    - ``--name``: the name of the Secret, such as ``crm_api_key``. Required.
    - ``--username``: a user who may read the Secret, normally its owner. Required.

    If the user or the Secret doesn't exist, or the value can't be decrypted, the command logs the reason and prints
    no value. Its exit status is 0 in these cases too, so a script must not rely on it.
    """

    def add_arguments(self, parser):
        """
        Add the ``--name`` and ``--username`` options, both of which :meth:`handle` requires.

        :param parser: The command's argument parser.
        """
        parser.add_argument(
            "--name",
            type=str,
            help="The name of the Smarter Secret to retrieve. This is the name of the Secret, not the key.",
        )
        parser.add_argument(
            "--username",
            type=str,
            help="The user who may read the Secret: its owner, or a user it is shared with.",
        )

    def handle(self, *args, **options):
        """
        Find the Secret, decrypt it, and write its value to the standard output.

        A failure is logged, and doesn't raise an exception.

        :param args: Positional arguments (unused).
        :param options: The parsed options: ``name`` and ``username``.
        """
        self.handle_begin()

        name = options.get("name")
        if not name:
            self.handle_completed_failure(msg="You must provide a name for the Secret")
            return
        username = options.get("username")
        if not username:
            self.handle_completed_failure(msg="No username provided. You must provide --username.")
            return

        try:
            user = User.objects.get(username=username)
        except User.DoesNotExist:
            self.handle_completed_failure(msg=f"User '{username}' does not exist.")
            return

        user_profile = UserProfile.get_cached_object(user=user)
        if not user_profile:
            self.handle_completed_failure(msg=f"User profile for '{username}' does not exist.")
            return

        try:
            secret = Secret.objects.filter(name=name).with_read_permission_for(user).first()
            if not secret:
                raise Secret.DoesNotExist()
            decrypted_value = secret.get_secret(update_last_accessed=False)
            self.stdout.write(self.style.SUCCESS(f"Secret '{name}' for user '{username}': {decrypted_value}"))
        except Secret.DoesNotExist:
            self.handle_completed_failure(msg=f"Secret '{name}' does not exist for user '{username}'.")
            return
        # pylint: disable=W0718
        except Exception as e:
            self.handle_completed_failure(msg=f"Error retrieving Secret '{name}': {e}")
            return

        self.handle_completed_success()
