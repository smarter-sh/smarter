"""Test how an API key is identified, tagged, cached and serialized, :mod:`smarter.apps.core.drf.models`."""

import uuid
from datetime import timedelta
from typing import Union

from django.contrib.auth.models import AnonymousUser, User
from django.utils import timezone

from smarter.apps.core.account.membership import set_account_admin
from smarter.apps.core.account.tests.factories import (
    factory_account_teardown,
    mortal_user_factory,
)
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.apps.core.drf.serializers.authtoken import (
    SmarterAuthTokenSerializer,
    SmarterCamelCaseSerializer,
)


class AuthTokenCamelCaseSerializer(SmarterCamelCaseSerializer):
    """
    A minimal subclass of SmarterCamelCaseSerializer, with which one test checks the names of the fields.

    SmarterCamelCaseSerializer needs a model and fields to serialize. This class gives it three fields of an API key, of
    which two have names that must become camelCase. No platform code uses it.
    """

    class Meta:
        model = SmarterAuthToken
        fields = ["name", "is_active", "last_used_at"]


class TestSmarterAuthTokenMore(TestAccountMixin):
    """
    Test how an API key is identified, tagged, cached and serialized.

    A key's primary key is the digest of its token, which must not appear in a url or a log. Its ``key_id`` is the
    public identifier instead, so ``id``, ``hashed_id``, the record locator and the manifest's url all use it. The
    cached list of a user's keys must immediately reflect a key that is created, renamed or deleted.

    :meth:`setUp` creates a key of the account's admin. The names of the keys start with ``test_models_more``, by which
    they are deleted after each test.
    """

    def setUp(self):
        super().setUp()
        self.token, self.key = SmarterAuthToken.objects.create(  # type: ignore[misc]
            user_profile=self.user_profile, name="test_models_more", user=self.admin_user, description="d"
        )
        self.addCleanup(
            SmarterAuthToken.objects.filter(user_profile=self.user_profile, name__startswith="test_models_more").delete
        )

    def test_create_with_prefix_and_expiry(self):
        token, key = SmarterAuthToken.objects.create(  # type: ignore[misc]
            user_profile=self.user_profile,
            name="test_models_more_expiry",
            user=self.admin_user,
            prefix="smr_",
            expiry=timedelta(days=1),
        )
        self.assertTrue(key.startswith("smr_"))
        self.assertIsNotNone(token.expiry)

    def test_locator(self):
        locator = self.token.record_locator
        self.assertTrue(locator.startswith("smarterauthtoken-"))
        self.assertEqual(SmarterAuthToken.get_object_by_locator(locator), self.token)
        self.assertIsNone(SmarterAuthToken.get_object_by_locator("secret-123"))
        self.assertIsNone(SmarterAuthToken.get_object_by_locator("smarterauthtoken-not-a-uuid"))
        self.assertIsNone(SmarterAuthToken.get_object_by_locator(f"smarterauthtoken-{uuid.uuid4()}"))

    def test_tags_list(self):
        """The tags are in alphabetical order, and a change is returned immediately."""
        self.assertEqual(self.token.tags_list, [])
        self.token.tags.set(["b", "a"])
        self.assertEqual(self.token.tags_list, ["a", "b"])
        self.token.tags.remove("a")
        self.assertEqual(self.token.tags_list, ["b"])

    def test_clone_keeps_the_tags(self):
        """A clone has tags of its own, with the same names."""
        self.token.tags.set(["b", "a"])
        clone = self.token.clone(new_name="test_models_more_clone")
        self.token.tags.clear()
        self.assertEqual(clone.tags_list, ["a", "b"])

    def test_clone_keeps_the_expiry(self):
        """A clone expires when the original does, also if that is in the past, and never if the original never does."""
        self.assertIsNone(self.token.clone(new_name="test_models_more_no_expiry").expiry)
        for days in (30, -1):
            with self.subTest(days=days):
                self.token.expiry = timezone.now() + timedelta(days=days)
                clone = self.token.clone(new_name=f"test_models_more_clone_{abs(days)}")
                clone.refresh_from_db()
                self.assertAlmostEqual(clone.expiry, self.token.expiry, delta=timedelta(seconds=5))

    def test_who_may_read_a_key(self):
        """The owner, their account's administrator and a superuser may read a key; a colleague can't."""
        owner = self.non_admin_user
        key, _ = SmarterAuthToken.objects.create(  # type: ignore[misc]
            user_profile=self.non_admin_user_profile, name="test_models_more_owned", user=owner
        )
        self.addCleanup(SmarterAuthToken.objects.filter(pk=key.pk).delete)
        colleague, _, colleague_profile = mortal_user_factory(account=self.account)
        self.addCleanup(factory_account_teardown, user=colleague, account=None, user_profile=colleague_profile)
        administrator, _, administrator_profile = mortal_user_factory(account=self.account)
        self.addCleanup(factory_account_teardown, user=administrator, account=None, user_profile=administrator_profile)
        set_account_admin(administrator_profile, True)

        readers: dict[str, tuple[Union[User, AnonymousUser], bool]] = {
            "owner": (owner, True),
            "colleague": (colleague, False),
            "administrator": (administrator, True),
            "superuser": (self.admin_user, True),
            "anonymous": (AnonymousUser(), False),
        }
        for name, (user, may_read) in readers.items():
            with self.subTest(reader=name):
                readable = SmarterAuthToken.objects.with_read_permission_for(user)
                self.assertEqual(readable.filter(pk=key.pk).exists(), may_read)
                self.assertEqual(key.is_visible_to(user), may_read)

    def test_get_cached_objects(self):
        """Test the cached queries by user profile, by user profile and name, and by user and name."""
        by_profile = SmarterAuthToken.get_cached_objects(user_profile=self.user_profile, invalidate=True)
        self.assertIn(self.token, list(by_profile))
        by_name = SmarterAuthToken.get_cached_objects(
            user_profile=self.user_profile, name=self.token.name, invalidate=True
        )
        self.assertEqual(list(by_name), [self.token])
        by_user = SmarterAuthToken.get_cached_objects(user=self.admin_user, name=self.token.name, invalidate=True)
        self.assertEqual(list(by_user), [self.token])

    def test_camel_case_serializer(self):
        data = AuthTokenCamelCaseSerializer(self.token, context={"request": None}).data
        self.assertEqual(data["name"], self.token.name)
        self.assertIn("isActive", data)
        self.assertIn("lastUsedAt", data)
        self.assertIsNone(AuthTokenCamelCaseSerializer(self.token, context="not a dict").request)

    def test_identifiers(self):
        """Test that a key's ``id`` and ``hashed_id`` are its ``key_id``, and that its string form hides the digest."""
        self.assertEqual(self.token.id, str(self.token.key_id))
        self.assertEqual(self.token.hashed_id, str(self.token.key_id))
        self.assertTrue(self.token.identifier)
        self.assertNotEqual(self.token.identifier, self.token.digest)
        self.assertIn(self.token.identifier, str(self.token))
        # str() is written to logs, so it doesn't name the user.
        self.assertNotIn(self.token.user.get_username(), str(self.token))

    def test_manifest_url(self):
        self.assertEqual(self.token.manifest_url, f"/authtoken/{self.token.key_id}/")

    def test_serializer_identifiers(self):
        """Test that the serializer returns the key's id and manifest url, which the web console uses."""
        data = SmarterAuthTokenSerializer(self.token, context={"request": None}).data
        self.assertEqual(data["id"], str(self.token.key_id))
        self.assertEqual(data["manifestUrl"], self.token.manifest_url)

    def test_get_cached_objects_without_a_user_profile(self):
        """Without a user profile or a user, the query still returns a queryset."""
        self.assertIsNotNone(SmarterAuthToken.get_cached_objects(invalidate=True))

    def test_a_new_key_is_in_the_cached_list_at_once(self):
        """Saving a new key invalidates the user's cached list."""
        cached = list(SmarterAuthToken.get_cached_objects(user_profile=self.user_profile))
        new_token, _ = SmarterAuthToken.objects.create(  # type: ignore[misc]
            user_profile=self.user_profile, name="test_models_more_new", user=self.admin_user
        )
        self.assertNotIn(new_token, cached)
        self.assertIn(new_token, list(SmarterAuthToken.get_cached_objects(user_profile=self.user_profile)))

    def test_a_deleted_key_leaves_the_cached_list_at_once(self):
        by_name = SmarterAuthToken.get_cached_objects(user_profile=self.user_profile, name=self.token.name)
        self.assertEqual(list(by_name), [self.token])
        self.token.delete()
        self.assertEqual(
            list(SmarterAuthToken.get_cached_objects(user_profile=self.user_profile, name=self.token.name)), []
        )

    def test_a_renamed_key_leaves_its_old_name(self):
        """After a rename, only the new name finds the key."""
        old_name = self.token.name
        token = SmarterAuthToken.objects.get(pk=self.token.pk)
        self.assertEqual(
            list(SmarterAuthToken.get_cached_objects(user_profile=self.user_profile, name=old_name)), [token]
        )
        token.name = "test_models_more_renamed"
        token.save()
        self.assertEqual(list(SmarterAuthToken.get_cached_objects(user_profile=self.user_profile, name=old_name)), [])
        renamed = SmarterAuthToken.get_cached_objects(user_profile=self.user_profile, name="test_models_more_renamed")
        self.assertEqual(list(renamed), [token])
