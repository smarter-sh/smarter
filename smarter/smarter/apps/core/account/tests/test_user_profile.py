"""Test a UserProfile's preferred language, and a user's profiles in several accounts."""

from django.conf import settings
from django.utils import translation

from smarter.apps.core.account.models import UserProfile, active_language

from .factories import admin_user_factory
from .mixins import TestAccountMixin


class TestActiveLanguage(TestAccountMixin):
    """
    Test that active_language() returns the active language if the console offers it, and English otherwise.

    The languages are those of ``settings.LANGUAGES``. The tests activate and deactivate one with Django's
    ``translation``.
    """

    def test_active_language(self):
        cases = {"en": "en", "es": "es", "es-mx": "es", "fr-ca": "fr", "pt-br": "pt-br", "de": "en"}
        for active, expected in cases.items():
            with self.subTest(active=active):
                with translation.override(active):
                    self.assertEqual(active_language(), expected)

    def test_no_active_language(self):
        with translation.override(None):
            self.assertEqual(active_language(), settings.LANGUAGE_CODE)


class TestUserProfileLanguage(TestAccountMixin):
    """
    Test that a new UserProfile prefers English, and that its choices are ``settings.LANGUAGES``.

    The first test reads the test account's profile, and the second the model's field.
    """

    def test_default_is_english(self):
        self.assertEqual(UserProfile._meta.get_field("language").default, settings.LANGUAGE_CODE)
        self.assertEqual(self.user_profile.language, settings.LANGUAGE_CODE)

    def test_choices_are_settings_languages(self):
        choices = UserProfile._meta.get_field("language").choices
        assert choices is not None
        self.assertEqual(list(choices), list(settings.LANGUAGES))


class TestUserProfileMultipleAccounts(TestAccountMixin):
    """
    Test get_cached_object() for a user who has a UserProfile in each of two accounts.

    The newest profile is the default. Belonging to several accounts is normal, so it must not log a WARNING.
    """

    def test_newest_profile_without_warning(self):
        """A second account's profile is the default, and is not logged as a WARNING."""
        other_user, other_account, other_profile = admin_user_factory()
        second_profile = UserProfile.objects.create(user=self.non_admin_user, account=other_account, is_test=True)
        try:
            with self.assertNoLogs("smarter.apps.core.account.models.user_profile.lookups", level="WARNING"):
                profile = UserProfile.get_cached_object(user=self.non_admin_user, invalidate=True)
            self.assertEqual(profile, second_profile)
        finally:
            # Not factory_account_teardown(): it also deletes every is_test profile, this class's fixtures too.
            second_profile.delete()
            other_profile.delete()
            other_user.delete()
            other_account.delete()
            UserProfile.get_cached_object(user=self.non_admin_user, invalidate=True)
