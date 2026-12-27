"""
The people whom an account's emails are sent to, and the welcome and Slack invitation emails.

An account's contacts are separate from its users. A contact can be someone who never signs in, such as a billing
address, although each user of an account becomes a contact automatically.

**What it provides**

- :class:`AccountContact`, a contact, with methods that send an email to one contact, to an account's primary contact,
  or to all of its contacts.
- :class:`ContactEmail`, an email that a contact can unsubscribe from. There are two: :data:`WELCOME_EMAIL` and
  :data:`SLACK_INVITATION_EMAIL`. :func:`send_contact_email` sends either one to any address.
- :func:`unsubscribe_url` and :func:`unsubscribe_email_address`, which create and read the signed link in the footer of
  those two emails.

**How it works**

1. Jane joins an account, and her new UserProfile calls
   :meth:`~smarter.apps.core.account.models.UserProfile.add_to_account_contacts`, which saves an AccountContact.
2. :meth:`AccountContact.save` sends her the welcome email, in her language, and records when.
3. Two days later, the hourly Celery Beat task calls :meth:`AccountContact.send_slack_invitation_emails`, which sends
   her the Slack invitation.
4. If she follows the unsubscribe link in either email, :meth:`AccountContact.unsubscribe` marks her address in every
   account, and she isn't sent these two emails again. She still receives account notices, such as the news that a
   custom domain was verified.

**Security**

An unsubscribe link holds the email address, signed with ``settings.SECRET_KEY``, so that nobody can unsubscribe another
person's address.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Optional, Union
from urllib.parse import urljoin

# django stuff
from django.conf import settings
from django.core import signing
from django.db import models
from django.template.loader import render_to_string
from django.utils import timezone, translation
from django.utils.functional import Promise
from django.utils.translation import gettext_lazy

# our stuff
from smarter.apps.core.account.const import SLACK_INVITATION_EMAIL_DELAY
from smarter.apps.core.infrastructure.services import infrastructure
from smarter.common.conf import smarter_settings
from smarter.common.exceptions import SmarterValueError
from smarter.lib import logging
from smarter.lib.django.models import TimestampedModel
from smarter.lib.django.validators import SmarterValidator
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType

from .account import Account, welcome_email_context

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ACCOUNT_LOGGING])


def welcome_email_languages() -> list[str]:
    """
    Return the codes of the languages in which the welcome email can be sent.

    They are the codes of ``settings.LANGUAGES``, e.g. ``en``, ``es``, ``fr`` and ``pt-br``. The management commands
    that send the welcome email offer them as the choices of ``--language``.

    :returns: The language codes, in the order of ``settings.LANGUAGES``.
    """
    return [code for code, _ in settings.LANGUAGES]


UNSUBSCRIBE_SALT = "smarter.apps.core.account.models.account_contact.unsubscribe"
"""The salt of the unsubscribe tokens' signature.

A value that is signed elsewhere in Smarter isn't a valid token.
"""


@dataclass(frozen=True)
class ContactEmail:
    """
    An HTML email that Smarter sends to account contacts, and that they can unsubscribe from.

    The two instances, :data:`WELCOME_EMAIL` and :data:`SLACK_INVITATION_EMAIL`, are constants of this module.
    :func:`send_contact_email` renders and sends one, unless the recipient's address unsubscribed. Other emails to a
    contact are sent with :meth:`AccountContact.send_email`, which ignores unsubscriptions.

    :param name: A name for log messages, e.g. ``welcome``.
    :param template_name: The template of the email's body, e.g. ``account/email/welcome.html``. It is rendered with the
        values of :func:`contact_email_context`.
    :param subject: The email's subject. It is marked with ``gettext_lazy``, so that it is translated into the
        recipient's language when the email is sent, not when this module is imported.
    """

    name: str
    template_name: str
    subject: Union[str, Promise]


WELCOME_EMAIL = ContactEmail(
    name="welcome",
    template_name="account/email/welcome.html",
    subject=gettext_lazy("Welcome to Smarter!"),
)
"""The welcome email, which a new :class:`AccountContact` receives when it is first saved."""

SLACK_INVITATION_EMAIL = ContactEmail(
    name="Slack invitation",
    template_name="account/email/slack-invitation.html",
    subject=gettext_lazy("Join the Smarter community on Slack"),
)
"""The invitation to the Slack community, which follows the welcome email by ``SLACK_INVITATION_EMAIL_DELAY``."""


def unsubscribe_token(email: str) -> str:
    """
    Return the signed token of an email address's unsubscribe link.

    The token never expires, so that the link in an old email still works, and is the same every
    time for the same address. It is signed with ``settings.SECRET_KEY``, so that nobody can
    unsubscribe someone else's address.

    :param email: The email address.
    :returns: The token, which is safe in a url path.
    """
    return signing.Signer(salt=UNSUBSCRIBE_SALT).sign_object(email.strip().lower())


def unsubscribe_email_address(token: str) -> str:
    """
    Return the email address of an unsubscribe token.

    :param token: A token that :func:`unsubscribe_token` made.
    :returns: The email address, in lower case.
    :raises django.core.signing.BadSignature: If the token was not signed by this platform, or was changed.
    """
    return str(signing.Signer(salt=UNSUBSCRIBE_SALT).unsign_object(token))


def unsubscribe_url(email: str) -> str:
    """
    Return the absolute url of an email address's unsubscribe page.

    :param email: The email address.
    :returns: The url, on the platform's domain, e.g.
        ``https://platform.example.com/account/unsubscribe/<token>/``.
    """
    # pylint: disable=import-outside-toplevel
    from smarter.apps.core.account.urls import AccountReverseNames
    from smarter.lib.django.shortcuts import reverse

    path = reverse(
        f"{AccountReverseNames.namespace}:{AccountReverseNames.unsubscribe}",
        kwargs={"token": unsubscribe_token(email)},
        urlconf=settings.ROOT_URLCONF,
    )
    url = urljoin(smarter_settings.environment_url, path)
    return SmarterValidator.urlify(url, environment=smarter_settings.environment)


def contact_email_context(
    first_name: str, email: str, password_emailed: Optional[bool] = None, api_key_emailed: bool = False
) -> SmarterDictType:
    """
    Return the context of a :class:`ContactEmail`'s template.

    It is :func:`~smarter.apps.core.account.models.welcome_email_context`, plus the recipient's
    ``unsubscribe_url``, which the footer of every contact email links to.

    :param first_name: The recipient's first name, or an empty string.
    :param email: The recipient's email address.
    :param password_emailed: Whether the recipient is emailed their password separately. Defaults to the platform's
        switch.
    :param api_key_emailed: Whether the recipient is a student who is emailed an API key separately.
    :returns: The context.
    """
    context = welcome_email_context(
        first_name=first_name, password_emailed=password_emailed, api_key_emailed=api_key_emailed
    )
    context["unsubscribe_url"] = unsubscribe_url(email)
    return context


# pylint: disable=too-many-arguments
def send_contact_email(
    contact_email: ContactEmail,
    email: str,
    first_name: str = "",
    language: Optional[str] = None,
    quiet: bool = False,
    password_emailed: Optional[bool] = None,
    api_key_emailed: bool = False,
) -> bool:
    """
    Send a :class:`ContactEmail` to an email address, unless the address unsubscribed.

    The address doesn't need to belong to an :class:`AccountContact`, so that the
    ``send_slack_invitation_email`` management command can send the Slack invitation to
    anyone. The email has ``List-Unsubscribe`` headers (RFC 8058), so that mail clients show
    their own unsubscribe button, which posts to the same page as the link in the footer.

    :param contact_email: The email to send, e.g. :data:`WELCOME_EMAIL`.
    :param email: The recipient's email address.
    :param first_name: The recipient's first name, for the greeting. Empty for a generic greeting.
    :param language: A language code of ``settings.LANGUAGES``. Defaults to ``settings.LANGUAGE_CODE``.
    :param quiet: True to only log what would have been sent, e.g. for a test contact.
    :param password_emailed: Whether the recipient is emailed their password separately. Defaults to the platform's
        switch.
    :param api_key_emailed: Whether the recipient is a student who is emailed an API key separately.
    :returns: True if the email was sent.
    :raises SmarterValueError: If the language is not one of ``settings.LANGUAGES``.
    """
    language = language or settings.LANGUAGE_CODE
    if language not in welcome_email_languages():
        raise SmarterValueError(f"Unknown language {language}. Choose one of {', '.join(welcome_email_languages())}.")
    unsubscribed_at = AccountContact.unsubscribed_at_of(email)
    if unsubscribed_at:
        logger.info(
            "Not sending the %s email to %s, who unsubscribed on %s",
            contact_email.name,
            email,
            unsubscribed_at.isoformat(),
        )
        return False
    with translation.override(language):
        context = contact_email_context(
            first_name=first_name,
            email=email,
            password_emailed=password_emailed,
            api_key_emailed=api_key_emailed,
        )
        body = render_to_string(contact_email.template_name, context)
        subject = str(contact_email.subject)
    logger.debug("Sending the %s %s email to %s", language, contact_email.name, email)
    return infrastructure.email.send_email(
        subject=subject,
        to=email,
        body=body,
        html=True,
        quiet=quiet,
        headers={
            "List-Unsubscribe": f"<{context['unsubscribe_url']}>",
            "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
        },
    )


class AccountContact(TimestampedModel):
    """
    A person to notify about an account, whether or not that person can sign in to Smarter.

    Every group that an account stands for has people who need to hear from Smarter about it, and they aren't always
    the people who use it. For example, an account's contacts might be:

    - the employees who build LLMClients in the account, each of whom is also a user;
    - the manager who is responsible for the account, and never signs in;
    - a shared mailbox, such as ``it-helpdesk@example.com``, which isn't a person at all;
    - the instructor of a class section, who is told when the section's custom domain is ready.

    **How a contact differs from a user**

    A :class:`~smarter.apps.core.account.models.UserProfile` lets a user work in an account. A contact is only a name
    and an email address in the account's address book: it gives no access to anything. The two are not linked by a
    foreign key, but saving a new UserProfile also creates a contact for its user, so an account's users normally
    receive its notices. An operator adds other contacts with ``manage.py add_account_contact`` or the Django admin.

    One contact of each account is its primary contact, to whom Smarter sends notices that need only one reader, such
    as the news that an LLMClient was deployed. The first user of an account becomes its primary contact.

    Saving a new contact sends an email. :meth:`save` sends the welcome email to every contact that hasn't been
    welcomed, so set ``is_test`` in a test or a script: the emails of a test contact are only logged.

    **Fields**

    - ``account``, ``first_name``, ``last_name``, ``email`` and ``phone``: an email address appears once per account,
      and may appear in several accounts.
    - ``is_primary``: marks the account's primary contact. An account has at most one.
    - ``welcomed``: whether the welcome email was attempted. ``welcomed_at`` says when it was sent, and is empty if it
      never was, e.g. because the address had unsubscribed.
    - ``slack_invited_at``: when the Slack invitation was sent to the email address, in any account.
    - ``unsubscribed_at``: when the address unsubscribed from those two emails. It is empty while the address is
      subscribed.

    **Methods to start with**

    - :meth:`send_email`, :meth:`send_email_to_primary_contact` and :meth:`send_email_to_account` send an account notice
      to one contact, the primary contact, or every contact.
    - :meth:`unsubscribe` stops the welcome and Slack invitation emails to an address.

    **Example**::

        AccountContact.send_email_to_primary_contact(
            account=account,
            subject="Your domain is verified",
            body="www.example.com is ready to use.",
        )
    """

    # pylint: disable=missing-class-docstring
    class Meta:
        verbose_name = "Account Contact"
        verbose_name_plural = "Account Contacts"
        constraints = [
            models.UniqueConstraint(fields=["account", "email"], name="account_accountcontact_unique"),
        ]

    account = models.ForeignKey(Account, on_delete=models.CASCADE, related_name="contacts")
    first_name = models.CharField(max_length=255)
    last_name = models.CharField(max_length=255)
    email = models.EmailField()
    phone = models.CharField(max_length=20, blank=True, null=True)
    is_primary = models.BooleanField(
        default=False,
        help_text="Indicates if this contact is the primary contact for the account. Only one contact can be primary per account.",
    )
    is_test = models.BooleanField(
        default=False, help_text="Indicates if this contact is used for unit testing purposes."
    )
    welcomed = models.BooleanField(
        default=False, help_text="Indicates if a welcome email has been sent to this contact."
    )
    welcomed_at = models.DateTimeField(
        blank=True,
        null=True,
        help_text="When the welcome email was sent to this contact. Empty if it was never sent.",
    )
    slack_invited_at = models.DateTimeField(
        blank=True,
        null=True,
        help_text="When the Slack invitation email was sent to this contact's email address. Empty if it was never sent.",
    )
    unsubscribed_at = models.DateTimeField(
        blank=True,
        null=True,
        help_text="When this contact's email address unsubscribed from the welcome and Slack invitation emails. Empty while subscribed.",
    )

    def send_email(self, subject: str, body: str, html: bool = False, from_email: Optional[str] = None) -> bool:
        """
        Send an account notice to this contact.

        A contact who unsubscribed still receives it. Only the :class:`ContactEmail` emails respect
        :attr:`unsubscribed_at`. An email to a test contact is only logged.

        **Example**::

            contact.send_email(subject="Your API key expires soon", body="<p>It expires on Friday.</p>", html=True)

        :param subject: The email's subject.
        :param body: The email's body.
        :param html: Whether the body is HTML. Otherwise it is plain text.
        :param from_email: The sender's address. Defaults to the platform's.
        :returns: True if the email was sent.
        """

        return infrastructure.email.send_email(
            subject=subject, to=self.email, body=body, html=html, from_email=from_email, quiet=self.is_test
        )

    def preferred_language(self) -> str:
        """
        Return the language in which this contact is sent emails.

        It is the :attr:`UserProfile.language <smarter.apps.core.account.models.UserProfile.language>` of the account's
        user who has the contact's email address. A contact who isn't a user of the account gets
        ``settings.LANGUAGE_CODE``, English.

        :returns: A language code of ``settings.LANGUAGES``, e.g. ``en`` or ``es``.
        """
        language = self.account.user_profiles.filter(user__email=self.email).values_list("language", flat=True).first()
        return language or settings.LANGUAGE_CODE

    def send_welcome_email(
        self, language: Optional[str] = None, password_emailed: Optional[bool] = None, api_key_emailed: bool = False
    ) -> bool:
        """
        Send the welcome email to this contact, unless their address unsubscribed.

        :meth:`save` calls it for a new contact, and ``manage.py send_welcome_email`` sends it again. When the email is
        sent, :attr:`welcomed_at` records the time, and the Slack invitation email follows two days later.

        **Example**::

            contact.send_welcome_email(language="es")

        :param language: A language code of ``settings.LANGUAGES``, e.g. ``es`` or ``pt-br``. Defaults to
            :meth:`preferred_language`.
        :param password_emailed: Whether the contact is emailed their password separately, which the email then says.
            Defaults to the ``enable_new_user_password_email`` switch.
        :param api_key_emailed: Whether the contact is a student who is emailed an API key separately, which the email
            then says.
        :returns: True if the email was sent.
        :raises SmarterValueError: If the language is not one of ``settings.LANGUAGES``.
        """
        sent = send_contact_email(
            WELCOME_EMAIL,
            email=self.email,
            first_name=self.first_name,
            language=language or self.preferred_language(),
            quiet=self.is_test,
            password_emailed=password_emailed,
            api_key_emailed=api_key_emailed,
        )
        if sent:
            self.welcomed_at = timezone.now()
            if self.pk:
                AccountContact.objects.filter(pk=self.pk).update(welcomed_at=self.welcomed_at)
        return sent

    def send_slack_invitation_email(self, language: Optional[str] = None) -> bool:
        """
        Send the Slack invitation email to this contact, unless their address unsubscribed.

        The email invites them to the Slack workspace of ``smarter_settings.platform_branding_url_slack``. When it is
        sent, :attr:`slack_invited_at` records the time on every contact that has the same email address, so that a
        person who is a contact of several accounts is invited once.

        :param language: A language code of ``settings.LANGUAGES``. Defaults to :meth:`preferred_language`.
        :returns: True if the email was sent.
        :raises SmarterValueError: If the language is not one of ``settings.LANGUAGES``.
        """
        sent = send_contact_email(
            SLACK_INVITATION_EMAIL,
            email=self.email,
            first_name=self.first_name,
            language=language or self.preferred_language(),
            quiet=self.is_test,
        )
        if sent:
            self.slack_invited_at = timezone.now()
            AccountContact.objects.filter(email__iexact=self.email).update(slack_invited_at=self.slack_invited_at)
        return sent

    @classmethod
    def due_slack_invitations(cls, now: Optional[datetime] = None) -> "models.QuerySet[AccountContact]":
        """
        Return the contacts to whom the Slack invitation email should now be sent.

        They were sent the welcome email at least ``SLACK_INVITATION_EMAIL_DELAY`` (two days) ago, haven't been invited,
        and haven't unsubscribed. Two kinds of contact are never included: a test contact, and one who was welcomed
        before :attr:`welcomed_at` existed, which has no date.

        :param now: The current time. Defaults to ``timezone.now()``.
        :returns: The contacts, those welcomed longest ago first.
        """
        now = now or timezone.now()
        return cls.objects.filter(
            welcomed_at__lte=now - SLACK_INVITATION_EMAIL_DELAY,
            slack_invited_at__isnull=True,
            unsubscribed_at__isnull=True,
            is_test=False,
        ).order_by("welcomed_at", "pk")

    @classmethod
    def send_slack_invitation_emails(cls) -> int:
        """
        Send the Slack invitation email to every contact in :meth:`due_slack_invitations`.

        The Celery Beat task :func:`smarter.apps.core.account.tasks.contacts.send_slack_invitation_emails` calls it
        hourly. Each address is sent one email, even if several contacts have it.

        Two runs at once can't both send the email, because each first claims the address, by setting
        :attr:`slack_invited_at` on its contacts. If the email isn't sent, the claim is removed, and the next run tries
        again.

        :returns: The number of emails sent.
        """
        now = timezone.now()
        sent_count = 0
        addresses: set[str] = set()
        for contact in cls.due_slack_invitations(now):
            address = contact.email.strip().lower()
            if address in addresses:
                continue
            addresses.add(address)
            claimed = cls.objects.filter(email__iexact=address, slack_invited_at__isnull=True).update(
                slack_invited_at=now
            )
            if not claimed:
                continue
            sent = False
            try:
                sent = contact.send_slack_invitation_email()
            finally:
                if not sent:
                    cls.objects.filter(email__iexact=address, slack_invited_at=now).update(slack_invited_at=None)
            if sent:
                sent_count += 1
        logger.info("sent %s Slack invitation emails.", sent_count)
        return sent_count

    @classmethod
    def unsubscribed_at_of(cls, email: str) -> Optional[datetime]:
        """
        Return when an email address unsubscribed from the welcome and Slack invitation emails.

        :param email: The email address, in any case.
        :returns: The earliest :attr:`unsubscribed_at` of the address's contacts, or None if it is subscribed.
        """
        return (
            cls.objects.filter(email__iexact=email.strip(), unsubscribed_at__isnull=False)
            .order_by("unsubscribed_at")
            .values_list("unsubscribed_at", flat=True)
            .first()
        )

    @classmethod
    def unsubscribe(cls, email: str) -> int:
        """
        Unsubscribe an email address from the welcome and Slack invitation emails.

        Every contact with the address, in every account, records the time in :attr:`unsubscribed_at`.
        A contact that is added later with the same address is unsubscribed when it is saved.

        :param email: The email address, in any case.
        :returns: The number of contacts that were unsubscribed: 0 if the address has no contact, or
            was already unsubscribed.
        """
        count = cls.objects.filter(email__iexact=email.strip(), unsubscribed_at__isnull=True).update(
            unsubscribed_at=timezone.now()
        )
        logger.info(
            "unsubscribed %s contacts with the email address %s.",
            count,
            email,
        )
        return count

    @classmethod
    def get_primary_contact(cls, account: Account) -> Optional["AccountContact"]:
        """
        Return the primary contact of an account.

        :param account: The account.
        :returns: The contact, or None if the account has no primary contact.
        """
        return cls.objects.filter(account=account, is_primary=True).first()

    # pylint: disable=too-many-arguments
    @classmethod
    def send_email_to_account(
        cls, account: Account, subject: str, body: str, html: bool = False, from_email: Optional[str] = None
    ) -> None:
        """
        Send an account notice to every contact of an account.

        It sends one email per contact, with :meth:`send_email`. A custom domain's verification task uses it, for
        example.

        :param account: The account.
        :param subject: The email's subject.
        :param body: The email's body.
        :param html: Whether the body is HTML. Otherwise it is plain text.
        :param from_email: The sender's address. Defaults to the platform's.
        """
        contacts = cls.objects.filter(account=account)
        for contact in contacts:
            contact.send_email(subject=subject, body=body, html=html, from_email=from_email)

    # pylint: disable=too-many-arguments
    @classmethod
    def send_email_to_primary_contact(
        cls, account: Account, subject: str, body: str, html: bool = False, from_email: Optional[str] = None
    ) -> None:
        """
        Send an account notice to the primary contact of an account.

        If the account has no primary contact, no email is sent, and an error is logged.

        :param account: The account.
        :param subject: The email's subject.
        :param body: The email's body.
        :param html: Whether the body is HTML. Otherwise it is plain text.
        :param from_email: The sender's address. Defaults to the platform's.
        """
        contact = cls.get_primary_contact(account)
        logger.debug(
            "Attempting to send email to primary contact for account %s. Found contact: %s, subject: %s, body: %s, html: %s, from_email: %s",
            account,
            contact,
            subject,
            body,
            html,
            from_email,
        )
        if contact:
            contact.send_email(subject=subject, body=body, html=html, from_email=from_email)
        else:
            logger.error(
                "No primary contact found for account %s",
                account,
            )

    def save(
        self,
        *args,
        language: Optional[str] = None,
        password_emailed: Optional[bool] = None,
        api_key_emailed: bool = False,
        **kwargs,
    ):
        """
        Save the contact, and send the welcome email if they haven't been welcomed.

        A new contact whose address unsubscribed in any account is unsubscribed too, and isn't sent the email. The
        contact is marked as :attr:`welcomed` after one attempt, whether or not the email was sent, so the next save
        doesn't try again.

        **Example**::

            contact = AccountContact(account=account, first_name="Jane", last_name="Doe", email="jane@example.com")
            contact.save(language="es")  # the welcome email is in Spanish

        :param args: Passed to Django's ``save()``.
        :param language: The language of the welcome email, if one is sent. Defaults to :meth:`preferred_language`.
        :param password_emailed: Whether the welcome email says that a password is emailed separately. See
            :meth:`send_welcome_email`.
        :param api_key_emailed: Whether the welcome email says that an API key is emailed separately.
        :param kwargs: Passed to Django's ``save()``.
        :raises SmarterValueError: If the contact is primary, and the account already has another primary contact.
        """
        logger.debug("called with args: %s, kwargs: %s", args, kwargs)
        if self.is_primary:
            # Check for another primary contact for this account (excluding self if updating)
            qs = AccountContact.objects.filter(account=self.account, is_primary=True)
            if self.pk:
                qs = qs.exclude(pk=self.pk)
            if qs.exists():
                raise SmarterValueError("There is already a primary contact for this account.")

        # a new contact of an address that unsubscribed is unsubscribed too.
        if self._state.adding and self.unsubscribed_at is None:
            self.unsubscribed_at = AccountContact.unsubscribed_at_of(self.email)

        super().save(*args, **kwargs)
        if not self.welcomed:
            self.send_welcome_email(
                language=language, password_emailed=password_emailed, api_key_emailed=api_key_emailed
            )
            self.welcomed = True
            self.save()

    def __str__(self) -> str:
        """
        Return the contact's first and last name.

        :returns: The full name.
        """
        return self.first_name + " " + self.last_name
