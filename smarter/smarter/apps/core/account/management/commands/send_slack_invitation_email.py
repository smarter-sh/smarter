"""
The ``send_slack_invitation_email`` command: invites one person to Smarter's Slack workspace immediately.

The Celery Beat task :func:`~smarter.apps.core.account.tasks.contacts.send_slack_invitation_emails` sends this email to
every account contact two days after their welcome email. An operator uses this command to send it at another time, to a
user, to an account contact, or to an address that Smarter doesn't know.

**Command line**

::

    python manage.py send_slack_invitation_email (--username=<username> | --email=<email>)
        [--first_name=<name>] [--language=<code>] [--force]

- ``--username``: the username of a user.
- ``--email``: the email address of a user, an account contact, or anybody else.
- ``--first_name``: the first name in the greeting. The default is that of the contact or the user.
- ``--language``: the language of the email, one of the codes of ``settings.LANGUAGES``, such as ``es``. The default is
  the user's preferred language (``UserProfile.language``), or English.
- ``--force``: send the email even if the address was already invited.

For example::

    python manage.py send_slack_invitation_email --username jdoe
    python manage.py send_slack_invitation_email --email jane@example.com --first_name Jane --language es

**Rules**

- The command records the time in ``AccountContact.slack_invited_at`` of every contact with the address, so that the
  Celery Beat task doesn't send the email again. For an address without a contact, it records nothing.
- An address that was already invited is refused, unless ``--force`` is given.
- An address that has unsubscribed is always refused.
"""

from typing import Optional

from django.conf import settings
from django.core.management.base import CommandError
from django.utils import timezone

from smarter.apps.core.account.management.lookups import get_user
from smarter.apps.core.account.models import (
    SLACK_INVITATION_EMAIL,
    AccountContact,
    User,
    UserProfile,
    send_contact_email,
    welcome_email_languages,
)
from smarter.lib.django.management.base import SmarterCommand


# pylint: disable=E1101
class Command(SmarterCommand):
    """
    Implements ``manage.py send_slack_invitation_email``, which sends the Slack invitation to one address.

    :meth:`handle` checks that the address has neither unsubscribed nor been invited, and sends the email. If the
    address has a contact and no ``--first_name`` was given, the contact sends the email and records the time. Otherwise
    the command does both itself.
    """

    def add_arguments(self, parser):
        """
        Define the command's options.

        :param parser: The command's argument parser.
        """
        parser.add_argument("--username", type=str, help="The username")
        parser.add_argument("--email", type=str, help="The email address, of a user or of anyone else")
        parser.add_argument("--first_name", type=str, help="The first name in the greeting")
        parser.add_argument(
            "--language",
            type=str,
            choices=welcome_email_languages(),
            help="The language of the email. Default: the user's preferred language, or English",
        )
        parser.add_argument(
            "--force", action="store_true", help="Send the email to an address that was already invited"
        )

    @staticmethod
    def preferred_language(email: str) -> str:
        """
        Return the preferred language of the user with an email address.

        :param email: The email address.
        :returns: The user's ``UserProfile.language``, or ``settings.LANGUAGE_CODE`` if no user has the address.
        """
        language = UserProfile.objects.filter(user__email__iexact=email).values_list("language", flat=True).first()
        return language or settings.LANGUAGE_CODE

    def handle(self, *args, **options):
        """
        Send the Slack invitation email.

        :param args: Unused.
        :param options: The parsed command-line options.
        :raises CommandError: If no email address is given, the user does not exist, the address has unsubscribed or was
            already invited, or the email could not be sent.
        """
        self.handle_begin()

        username: Optional[str] = options.get("username")
        email: Optional[str] = options.get("email")
        first_name: Optional[str] = options.get("first_name")
        language: Optional[str] = options.get("language")

        user: Optional[User] = None
        if username:
            user = get_user(username)
            email = email or user.email
        elif email:
            user = User.objects.filter(email__iexact=email).first()
        if not email:
            raise CommandError("Provide a --username, or an --email.")

        unsubscribed_at = AccountContact.unsubscribed_at_of(email)
        if unsubscribed_at:
            raise CommandError(f"{email} unsubscribed from these emails on {unsubscribed_at.isoformat()}.")

        contacts = AccountContact.objects.filter(email__iexact=email)
        invited_at = (
            contacts.filter(slack_invited_at__isnull=False)
            .order_by("slack_invited_at")
            .values_list("slack_invited_at", flat=True)
            .first()
        )
        if invited_at and not options.get("force"):
            raise CommandError(
                f"{email} was sent the Slack invitation email on {invited_at.isoformat()}. "
                "Add --force to send it again."
            )

        contact = contacts.first()
        if contact and not first_name:
            sent = contact.send_slack_invitation_email(language=language)
        else:
            if not first_name:
                first_name = user.first_name if user else ""
            sent = send_contact_email(
                SLACK_INVITATION_EMAIL,
                email=email,
                first_name=first_name,
                language=language or self.preferred_language(email),
            )
            if sent:
                contacts.update(slack_invited_at=timezone.now())

        if not sent:
            raise CommandError(f"The Slack invitation email was not sent to {email}. See the log for the reason.")
        self.handle_completed_success(f"Sent the Slack invitation email to {email}.")
