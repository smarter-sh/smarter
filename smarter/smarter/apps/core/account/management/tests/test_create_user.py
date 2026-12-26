"""Test the create_user management command.

The new user's password email is never sent: the infrastructure email service is patched.
"""

import re
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.management.base import CommandError
from django.utils import timezone
from knox import crypto

from smarter.apps.core.account.models import Account, AccountContact, UserProfile
from smarter.apps.core.drf.models import SmarterAuthToken

from .base import CommandTestBase

MODULE = "smarter.apps.core.account.management.commands.create_user"


class TestCreateUser(CommandTestBase):
    """
    Test that the command creates a user and adds them to an account, or updates an existing user.

    A new user without a password gets a random one, which is emailed if the option or the switch is on.
    ``--keep_existing`` adds an existing user to the account without changing them, and refuses a username or an email
    address of another user. :meth:`setUp` patches the infrastructure email service, and :meth:`create` runs the command
    for a user whose name is unique to the test.
    """

    def setUp(self):
        super().setUp()
        self.username = self.unique("test_create_user")
        self.email = f"{self.username}@example.com"
        self.addCleanup(AccountContact.objects.filter(account=self.account, email=self.email).delete)
        self.addCleanup(User.objects.filter(username=self.username).delete)
        patcher = patch(f"{MODULE}.infrastructure")
        self.infrastructure = patcher.start()
        self.addCleanup(patcher.stop)

    def create(self, **overrides):
        options = {
            "account_number": self.account.account_number,
            "username": self.username,
            "email": self.email,
            "first_name": "Test",
            "last_name": "User",
        }
        options.update(overrides)
        return self.run_command("create_user", **options)

    def test_new_user_with_random_password_and_email(self):
        """Test that a new user gets a random password, which is emailed when the switch is on."""
        with patch(f"{MODULE}.waffle.switch_is_active", return_value=True):
            output = self.create(admin=True)
        self.assertIn("Generated a random password", output)
        user = User.objects.get(username=self.username)
        self.assertTrue(user.is_staff)
        # an admin administers this account, and is never a superuser, who may read every account.
        self.assertFalse(user.is_superuser)
        self.assertTrue(UserProfile.objects.get(user=user, account=self.account).is_account_admin)
        self.assertTrue(AccountContact.objects.filter(account=self.account, email=self.email).exists())
        self.infrastructure.email.send_email.assert_called_once()
        # the email has the password: the admin gets no blind copy.
        kwargs = self.infrastructure.email.send_email.call_args.kwargs
        self.assertFalse(kwargs["bcc_admin"])
        # the password is in the email, and never in the command's output, which ends up in job logs.
        password = kwargs["body"].split("Password: ", 1)[1].strip()
        self.assertTrue(user.check_password(password))
        self.assertNotIn(password, output)

    def test_show_password_prints_the_generated_password(self):
        """Test that --show_password prints a new user's generated password."""
        with patch(f"{MODULE}.waffle.switch_is_active", return_value=True):
            output = self.create(show_password=True)
        body = self.infrastructure.email.send_email.call_args.kwargs["body"]
        password = body.split("Password: ", 1)[1].strip()
        self.assertIn(f"has been set to {password}", output)
        self.assertNotIn("Generated a random password", output)

    def test_existing_user_is_updated(self):
        self.create(password="first")
        self.create(password="second", first_name="Renamed")
        user = User.objects.get(username=self.username)
        self.assertTrue(user.check_password("second"))
        self.assertEqual(AccountContact.objects.get(account=self.account, email=self.email).first_name, "Renamed")
        self.assertFalse(user.is_staff)

    def test_unchanged_user_is_not_saved(self):
        """A repeated run with the same values, as in every deployment, saves nothing and reports it."""
        self.create(password="same")
        with patch.object(User, "save", autospec=True) as save, patch.object(AccountContact, "save") as contact_save:
            output = self.create(password="same")
        save.assert_not_called()
        contact_save.assert_not_called()
        self.assertIn("already exists, unchanged", output)
        self.assertNotIn("Skipping sending password email", output)

    def test_email_error_is_reported(self):
        self.infrastructure.email.send_email.side_effect = Exception("smtp down")
        with patch(f"{MODULE}.waffle.switch_is_active", return_value=True):
            self.create()
        self.assertTrue(User.objects.filter(username=self.username).exists())

    def test_unknown_account_and_invalid_email(self):
        """Each is refused with a message, and nothing is saved."""
        with self.assertRaisesRegex(CommandError, "Account with account number 0000-0000-0000 does not exist"):
            self.create(account_number="0000-0000-0000")
        self.assertFalse(User.objects.filter(username=self.username).exists())
        with self.assertRaisesRegex(CommandError, "Invalid email address: not an email"):
            self.create(email="not an email")
        self.assertFalse(User.objects.filter(username=self.username).exists())
        self.assertFalse(UserProfile.objects.filter(user__username=self.username).exists())

    def test_superuser(self):
        """Test that --superuser makes a superuser, who is staff too, and that a re-run without it changes neither."""
        self.create(superuser=True)
        user = User.objects.get(username=self.username)
        self.assertTrue(user.is_superuser)
        self.assertTrue(user.is_staff)
        self.assertTrue(UserProfile.objects.get(user=user, account=self.account).is_account_admin)
        self.create(admin=True)
        user.refresh_from_db()
        self.assertTrue(user.is_superuser)

    def test_keep_existing_creates_a_new_user(self):
        self.create(keep_existing=True)
        self.assertTrue(UserProfile.objects.filter(user__username=self.username, account=self.account).exists())

    def test_keep_existing_adds_the_same_person_to_the_account(self):
        """An existing user joins a second account, and nothing else about them changes."""
        self.create(password="first", language="es", admin=True)
        before = User.objects.get(username=self.username)
        second_account = Account.objects.create(company_name=self.unique("test_second"))
        self.addCleanup(second_account.delete)
        options = {
            "account_number": second_account.account_number,
            "email": self.email.upper(),
            "first_name": "Changed",
            "password": "second",
            "language": "fr",
            "keep_existing": True,
        }
        self.create(**options)
        after = User.objects.get(username=self.username)
        for field in ("email", "first_name", "last_name", "password", "is_staff", "is_superuser"):
            self.assertEqual(getattr(after, field), getattr(before, field), field)
        profile = UserProfile.objects.get(user=after, account=second_account)
        self.assertEqual(profile.language, "es")
        self.assertFalse(profile.is_account_admin)
        contact = AccountContact.objects.get(account=second_account, email=self.email)
        self.assertEqual(contact.first_name, "Test")
        # a second run finds them in the account, and leaves them alone.
        self.assertIn("already belongs to account", self.create(**options))

    def test_keep_existing_refuses_another_user(self):
        """Test that neither another user's username nor their email address is taken over."""
        self.create()
        with self.assertRaisesRegex(CommandError, "The username belongs to another user"):
            self.create(keep_existing=True, email=f"other_{self.email}")
        with self.assertRaisesRegex(CommandError, "The email address belongs to another user"):
            self.create(keep_existing=True, username=f"{self.username}_other")
        # a user who appears between the check and the creation isn't changed either.
        with patch(f"{MODULE}.matching_user", return_value=None):
            with self.assertRaisesRegex(CommandError, "already exists"):
                self.create(keep_existing=True, email=f"other_{self.email}")
        self.assertEqual(User.objects.get(username=self.username).email, self.email)

    def test_keep_existing_refuses_an_inactive_user(self):
        self.create()
        User.objects.filter(username=self.username).update(is_active=False)
        with self.assertRaisesRegex(CommandError, "is inactive"):
            self.create(keep_existing=True)
        self.assertFalse(User.objects.get(username=self.username).is_active)

    def test_language(self):
        """Test that the language is the user's preference, and the new account contact is welcomed in it."""
        with patch.object(AccountContact, "send_welcome_email") as send:
            self.create(language="es")
        send.assert_called_once_with(language="es", password_emailed=False, api_key_emailed=False)
        self.assertTrue(AccountContact.objects.get(account=self.account, email=self.email).welcomed)
        self.assertEqual(UserProfile.objects.get(user__username=self.username).language, "es")

    def test_default_language_and_update(self):
        """Test that a new user prefers English, and that --language changes an existing user's preference."""
        self.create()
        self.assertEqual(UserProfile.objects.get(user__username=self.username).language, "en")
        self.create(language="fr")
        self.assertEqual(UserProfile.objects.get(user__username=self.username).language, "fr")
        # without --language, the preference is kept.
        self.create()
        self.assertEqual(UserProfile.objects.get(user__username=self.username).language, "fr")

    def test_send_password_email_overrides_the_switch(self):
        """The option decides, whatever the switch's value, and the welcome email agrees with it."""
        separate_email = "You should receive your password in a separate text-only email."
        for send, switch in ((True, False), (False, True)):
            with self.subTest(send=send):
                User.objects.filter(username=self.username).delete()
                AccountContact.objects.filter(account=self.account, email=self.email).delete()
                self.infrastructure.reset_mock()
                with (
                    patch(f"{MODULE}.waffle.switch_is_active", return_value=switch),
                    patch("smarter.apps.core.account.models.account_contact.infrastructure") as welcome,
                ):
                    self.create(password="secret", send_password_email=send)
                self.assertEqual(self.infrastructure.email.send_email.called, send)
                welcome.email.send_email.assert_called_once()
                body = welcome.email.send_email.call_args.kwargs["body"]
                self.assertEqual(separate_email in body, send)
                # the profile uses the contact that was welcomed.
                contact = AccountContact.objects.get(account=self.account, email=self.email)
                self.assertEqual((contact.first_name, contact.last_name), ("Test", "User"))

    def test_existing_user_is_not_emailed_a_password(self):
        """An existing user isn't emailed a password, even if the option requests it."""
        self.create()
        self.create(password="another", send_password_email=True)
        self.create(keep_existing=True, send_password_email=True)
        self.infrastructure.email.send_email.assert_not_called()

    def test_password_email_language(self):
        """Test that the password email is written in the given language, and in English by default."""
        with patch(f"{MODULE}.waffle.switch_is_active", return_value=True):
            self.create(language="es", password="pässword")
        kwargs = self.infrastructure.email.send_email.call_args.kwargs
        self.assertEqual(kwargs["subject"], "Se creó tu cuenta de usuario de Smarter")
        self.assertIn("Contraseña: pässword", kwargs["body"])
        self.assertIn(f"Nombre de usuario: {self.username}", kwargs["body"])

    def test_password_email_english(self):
        with patch(f"{MODULE}.waffle.switch_is_active", return_value=True):
            self.create(password="secret")
        kwargs = self.infrastructure.email.send_email.call_args.kwargs
        self.assertEqual(kwargs["subject"], "Your Smarter user account has been created")
        self.assertIn("Password: secret\n", kwargs["body"])


class TestCreateStudent(CommandTestBase):
    """
    Test that the command emails a new API key to a user of a course's account, each time that it runs.

    A course is an account with ``has_students``. The new key replaces the previous one, and its value is in the email
    alone, never in a log. A user who is marked as a test's gets no key, and a failure to send the email leaves the user
    in place. :meth:`setUp` creates the course and patches the email service of the key and of the account contact, and
    :meth:`emailed_key` reads the key from the last email.
    """

    def setUp(self):
        super().setUp()
        self.course = Account.objects.create(company_name=self.unique("test_course"), has_students=True)
        self.addCleanup(self.course.delete)
        self.username = self.unique("test_student")
        self.email = f"{self.username}@example.com"
        self.addCleanup(User.objects.filter(username=self.username).delete)
        patcher = patch("smarter.apps.core.drf.student_keys.infrastructure")
        self.key_emails = patcher.start().email.send_email
        self.addCleanup(patcher.stop)
        # the welcome email, and the password's.
        patcher = patch("smarter.apps.core.account.models.account_contact.infrastructure")
        self.contact_emails = patcher.start().email.send_email
        self.addCleanup(patcher.stop)

    def create(self, account=None, **overrides):
        options = {
            "account_number": (account or self.course).account_number,
            "username": self.username,
            "email": self.email,
            "first_name": "Test",
            "last_name": "Student",
            "send_password_email": False,
        }
        options.update(overrides)
        return self.run_command("create_user", **options)

    def keys(self):
        return SmarterAuthToken.objects.filter(user__username=self.username)

    def emailed_key(self) -> str:
        """Return the key in the newest email's body, after checking that the body has only one."""
        kwargs = self.key_emails.call_args.kwargs
        found = set(re.findall(r"\b[0-9a-f]{64}\b", kwargs["body"]))
        self.assertEqual(len(found), 1)
        return found.pop()

    def test_new_student(self):
        """A new student is sent the welcome email and an API key, which is logged nowhere."""
        with self.assertLogs("smarter", level="DEBUG") as logs:
            output = self.create()
        api_key = self.keys().get()
        self.assertEqual(api_key.user_profile.account, self.course)
        weeks = (api_key.expiry - timezone.now()) / timedelta(weeks=1)
        self.assertAlmostEqual(weeks, 8, delta=0.01)

        self.key_emails.assert_called_once()
        kwargs = self.key_emails.call_args.kwargs
        self.assertEqual((kwargs["to"], kwargs["html"], kwargs["bcc_admin"]), (self.email, True, False))
        token = self.emailed_key()
        self.assertEqual(api_key.digest, crypto.hash_token(token))
        self.assertIn(f"--account_number {self.course.account_number} --api_key {token}", kwargs["body"])

        logged = "\n".join(logs.output)
        self.assertIn(f"emailed API key {api_key.key_id} to user {api_key.user.pk}", logged)
        self.assertNotIn(token, logged + output)
        self.assertIn(str(api_key.key_id), output)
        self.assertIn("a separate email with your own API key", self.contact_emails.call_args.kwargs["body"])

    def test_existing_student_gets_a_new_key(self):
        """Test that each run, with and without --keep_existing, replaces the key and emails the new one."""
        self.create()
        digests = {self.keys().get().digest}
        for options in ({"api_key_weeks": 2}, {"keep_existing": True}):
            with self.subTest(options=options):
                self.create(**options)
                digests.add(self.keys().get().digest)
        self.assertEqual(len(digests), 3)
        self.assertEqual(self.key_emails.call_count, 3)

    def test_weeks(self):
        self.create(api_key_weeks=2)
        weeks = (self.keys().get().expiry - timezone.now()) / timedelta(weeks=1)
        self.assertAlmostEqual(weeks, 2, delta=0.01)
        with self.assertRaisesRegex(CommandError, "must be 1 or more"):
            self.create(api_key_weeks=0)

    def test_a_member_of_another_account_joins_the_course(self):
        """Test that --keep_existing issues a key to a user who joins the course, as the Add New User page does."""
        self.create(account=self.account)
        self.assertFalse(self.keys().exists())
        self.key_emails.assert_not_called()
        self.assertNotIn("your own API key", self.contact_emails.call_args.kwargs["body"])
        self.create(keep_existing=True)
        self.assertEqual(self.keys().get().user_profile.account, self.course)
        self.key_emails.assert_called_once()

    def test_a_tests_user_gets_no_key(self):
        self.create(test=True)
        self.assertFalse(self.keys().exists())
        self.key_emails.assert_not_called()

    def test_a_failed_email_keeps_the_student(self):
        """Test that an SMTP failure is logged without its text, which may quote the email, and undoes nothing."""
        self.key_emails.side_effect = RuntimeError("quoted email")
        with self.assertLogs("smarter", level="ERROR") as logs:
            self.create()
        self.assertTrue(self.keys().exists())
        self.assertIn("could not email API key", logs.output[0])
        self.assertNotIn("quoted email", "".join(logs.output))
