"""Test the send_welcome_email management command.

The email is never sent: send_welcome_email() is patched.
"""

import re
from unittest.mock import patch

from django.core.management.base import CommandError

from smarter.apps.core.account.models import AccountContact, UserProfile

from .base import CommandTestBase


class TestSendWelcomeEmail(CommandTestBase):
    """
    Test that the command sends the welcome email once, to a user or to a contact of an account.

    The recipient is named by a username, by an email address, or by an account and an email address. An address that
    belongs to several accounts is refused unless the command names one. An unknown user or language is an error with a
    message, not a traceback. :meth:`setUp` patches ``AccountContact.send_welcome_email()``.
    """

    def setUp(self):
        super().setUp()
        patcher = patch.object(AccountContact, "send_welcome_email")
        self.send = patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(AccountContact.objects.filter(account=self.account, email=self.non_admin_user.email).delete)

    def test_by_username(self):
        self.run_command("send_welcome_email", username=self.non_admin_user.username)
        self.send.assert_called()
        self.assertTrue(AccountContact.objects.filter(account=self.account, email=self.non_admin_user.email).exists())

    def test_by_email(self):
        self.run_command("send_welcome_email", email=self.non_admin_user.email)
        self.send.assert_called()

    def test_existing_contact_is_sent_one_email(self):
        """Test that an existing contact is re-sent the welcome email once."""
        AccountContact.objects.create(
            account=self.account, email=self.non_admin_user.email, first_name="A", last_name="B"
        )
        self.send.reset_mock()
        self.run_command("send_welcome_email", username=self.non_admin_user.username)
        self.send.assert_called_once()

    def test_new_contact_is_sent_one_email(self):
        """Test that a new contact is sent the welcome email once."""
        self.run_command("send_welcome_email", username=self.non_admin_user.username)
        self.send.assert_called_once()

    def test_by_account_and_email(self):
        """Test that a contact who isn't a user is welcomed, with their email and account."""
        email = "test_welcome_contact@example.com"
        self.addCleanup(AccountContact.objects.filter(account=self.account, email=email).delete)
        for options in ({"account_number": self.account.account_number}, {"company_name": self.account.company_name}):
            with self.subTest(options=options):
                self.run_command("send_welcome_email", email=email, **options)
        self.assertTrue(AccountContact.objects.filter(account=self.account, email=email).exists())
        self.assertEqual(self.send.call_count, 2)

    def test_unknown_account(self):
        with self.assertRaisesRegex(
            CommandError, re.escape("There is no account with the account number 0000-0000-0000.")
        ):
            self.run_command("send_welcome_email", account_number="0000-0000-0000", email="a@example.com")

    def test_unknown_user_is_refused(self):
        """Test that an unknown username or email address is refused with a message, not a traceback."""
        for options, message in (
            ({"username": "no_such_user"}, "There is no user with the username no_such_user."),
            (
                {"email": "no_such_user@example.com"},
                "There is no user with the email address no_such_user@example.com.",
            ),
        ):
            with self.subTest(options=options):
                with self.assertRaisesRegex(CommandError, re.escape(message)):
                    self.run_command("send_welcome_email", **options)
        self.send.assert_not_called()

    def test_email_of_a_user_in_several_accounts_is_refused(self):
        """An email address of several user profiles is refused, with a message that requests the account."""
        with patch(
            "smarter.apps.core.account.management.commands.send_welcome_email.UserProfile.objects.get",
            side_effect=UserProfile.MultipleObjectsReturned,
        ):
            with self.assertRaisesRegex(CommandError, re.escape("belongs to several accounts")):
                self.run_command("send_welcome_email", email=self.non_admin_user.email)
        self.send.assert_not_called()

    def test_by_account_without_email_is_refused(self):
        """Test that an account without a username or an email is refused."""
        for options in (
            {"account_number": self.account.account_number},
            {"company_name": self.account.company_name},
            {},
        ):
            with self.subTest(options=options):
                with self.assertRaisesRegex(CommandError, re.escape("Provide a --username, or an --email")):
                    self.run_command("send_welcome_email", **options)
        self.send.assert_not_called()

    def test_language(self):
        """The email is sent in the given language, to a new and to an existing contact."""
        self.run_command("send_welcome_email", username=self.non_admin_user.username, language="es")
        self.send.assert_called_once_with(language="es", password_emailed=None, api_key_emailed=False)
        self.send.reset_mock()
        self.run_command("send_welcome_email", username=self.non_admin_user.username, language="pt-br")
        self.send.assert_called_once_with(language="pt-br")

    def test_default_language(self):
        self.run_command("send_welcome_email", username=self.non_admin_user.username)
        self.send.assert_called_once_with(language=None, password_emailed=None, api_key_emailed=False)

    def test_unknown_language_is_refused(self):
        with self.assertRaises(CommandError):
            self.run_command("send_welcome_email", "--language=xx", username=self.non_admin_user.username)
        self.send.assert_not_called()
