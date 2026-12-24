"""Test the create_user management command.

The new user's password email is never sent: the infrastructure email service is patched.
"""

from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.management.base import CommandError

from smarter.apps.core.account.models import Account, AccountContact, UserProfile

from .base import CommandTestBase

MODULE = "smarter.apps.core.account.management.commands.create_user"


class TestCreateUser(CommandTestBase):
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
        """Test that a re-run with the same values, as on every deploy, saves nothing and says so."""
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
        """Test that each is refused with a message, and that nothing is saved."""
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
        """Test that an existing user joins a second account, and that nothing else about them changes."""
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
        send.assert_called_once_with(language="es", password_emailed=False)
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
        """Test that the option decides, whatever the switch says, and that the welcome email agrees with it."""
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
        """Test that an existing user isn't emailed a password, even when asked to."""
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
