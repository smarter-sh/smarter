"""
Test the model of every resource that a user owns, MetaDataWithOwnershipModel, with Secret, a direct subclass.

The model is in :mod:`smarter.apps.core.account.models.metadata_with_ownership`. Each test gives its secrets new names,
because ``get_cached_object()`` caches a resource by its name and owner.
"""

from unittest.mock import PropertyMock, patch

from django.utils.crypto import get_random_string

from smarter.apps.backoffice.connection.models import SqlConnection
from smarter.apps.core.account.models import User, UserProfile
from smarter.apps.core.account.models.metadata_with_ownership import (
    SmarterQuerySetWithPermissions,
)
from smarter.apps.core.secret.models import Secret, SecretQuerySet
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.common.exceptions import SmarterValueError

from .mixins import TestAccountMixin


class TestMetaDataWithOwnership(TestAccountMixin):
    """
    Test who may read and manage a resource, its cached lookups, and cloning it.

    An account admin manages the resources of that account only. Names are unique per user profile, so two users of an
    account may each have a resource of the same name. A clone gets a new name and may get a new owner. :meth:`setUp`
    creates one Secret of the non-admin user and one of the account's admin, and :meth:`secret` creates others, shared
    with the account and deleted after the test.
    """

    def setUp(self):
        super().setUp()
        self.name = f"test_ownership_{get_random_string(8).lower()}"
        self.mine = self.secret(self.non_admin_user_profile, self.name)
        self.shared = self.secret(self.user_profile, f"{self.name}_shared")

    def secret(self, user_profile: UserProfile, name: str) -> Secret:
        secret = Secret.objects.create(
            user_profile=user_profile, name=name, encrypted_value=Secret.encrypt("v"), sharing="shared"
        )
        self.addCleanup(Secret.objects.filter(pk=secret.pk).delete)
        return secret

    def test_ownership(self):
        """An ordinary user owns their own secrets, and the generic queryset adds those of their account's admin."""
        user = self.non_admin_user
        self.assertIn(self.mine, Secret.objects.owned_by(user))
        self.assertNotIn(self.shared, Secret.objects.owned_by(user))
        # the generic queryset shares the account admin's resources. Secret's own doesn't: see
        # smarter.apps.core.secret.tests.test_secret_orm.TestSecretQuerySetPermissions.
        self.assertIn(self.shared, SmarterQuerySetWithPermissions(Secret).shared_with(user))
        self.assertNotIn(self.shared, Secret.objects.shared_with(user))
        # the manager's all() is typed as Django's QuerySet, though it returns a SecretQuerySet.
        everything = Secret.objects.all()
        assert isinstance(everything, SecretQuerySet)
        self.assertIn(self.mine, everything.owned_by(user))
        self.assertNotIn(self.shared, everything.shared_with(user))
        self.assertIn(self.mine, Secret.objects.with_ownership_permission_for(user))
        self.assertNotIn(self.shared, Secret.objects.with_ownership_permission_for(user))

    def test_account_admin_manages_their_account_only(self):
        """The account admin role applies to that account's resources, and to no other account's."""
        # pylint: disable=import-outside-toplevel
        from .factories import mortal_user_factory

        generic: SmarterQuerySetWithPermissions[Secret] = SmarterQuerySetWithPermissions(Secret)
        user = self.non_admin_user
        self.assertNotIn(self.shared, generic.with_ownership_permission_for(user))

        self.make_non_admin_an_account_admin()
        self.assertIn(self.shared, generic.with_ownership_permission_for(user))
        self.assertFalse(user.is_staff)

        # the same user is a plain member of another account, whose resources they don't manage.
        _, other_account, other_owner = mortal_user_factory()
        membership = UserProfile.objects.create(user=user, account=other_account, name=f"{self.name}_member")
        self.addCleanup(UserProfile.objects.filter(pk=membership.pk).delete)
        theirs = self.secret(other_owner, f"{self.name}_theirs")
        self.assertNotIn(theirs, generic.with_ownership_permission_for(user))

    def test_manager_passthroughs(self):
        """Test that the manager's queryset methods return the permission queryset."""
        qs = Secret.objects.filter(pk=self.mine.pk)
        self.assertEqual(list(Secret.objects.exclude(pk=self.shared.pk).filter(pk=self.mine.pk)), [self.mine])
        self.assertEqual(Secret.objects.none().count(), 0)
        self.assertEqual(Secret.objects.complex_filter({"pk": self.mine.pk}).get(), self.mine)
        self.assertEqual(Secret.objects.select_related("user_profile").filter(pk=self.mine.pk).get(), self.mine)
        # taggit's manager supports prefetching, which django-stubs can't see.
        tagged = Secret.objects.prefetch_related("tags")  # type: ignore[misc]
        self.assertEqual(tagged.filter(pk=self.mine.pk).get(), self.mine)
        self.assertEqual(Secret.objects.annotate().filter(pk=self.mine.pk).get(), self.mine)
        self.assertEqual(Secret.objects.alias().filter(pk=self.mine.pk).get(), self.mine)
        self.assertEqual(Secret.objects.order_by("name").filter(pk=self.mine.pk).get(), self.mine)
        self.assertEqual(Secret.objects.distinct().filter(pk=self.mine.pk).get(), self.mine)
        self.assertEqual(Secret.objects.union(qs).count(), Secret.objects.count())
        self.assertEqual(Secret.objects.intersection(qs).count(), 1)
        self.assertEqual(Secret.objects.difference(qs).count(), Secret.objects.count() - 1)
        self.assertEqual(Secret.objects.select_for_update().filter(pk=self.mine.pk).query.select_for_update, True)

    def test_get_cached_object(self):
        """Test the cached lookups by pk, by name and owner, by name and account, and by username."""
        self.assertEqual(Secret.get_cached_object(pk=self.mine.pk, invalidate=True), self.mine)
        self.assertEqual(Secret.get_cached_object(pk=self.mine.pk, taggit=False, invalidate=True), self.mine)
        self.assertEqual(Secret.get_cached_object(name=self.name, user_profile=self.non_admin_user_profile), self.mine)
        self.assertEqual(
            Secret.get_cached_object(
                name=self.name, user_profile=self.non_admin_user_profile, taggit=False, invalidate=True
            ),
            self.mine,
        )
        self.assertEqual(Secret.get_cached_object(name=self.name, username=self.non_admin_user.username), self.mine)
        self.assertEqual(
            Secret.get_cached_object(name=self.name, user=self.non_admin_user, account=self.account), self.mine
        )
        with self.assertRaises(SmarterValueError):
            Secret.get_cached_object(pk="not an int")  # type: ignore[arg-type]  # a wrong type, which must be refused

    def test_get_cached_object_by_account(self):
        """Test the lookup by name and account, of a resource that the account's admin doesn't own."""
        self.assertEqual(Secret.get_cached_object(name=self.name, account=self.account, invalidate=True), self.mine)
        self.assertEqual(
            Secret.get_cached_object(name=self.name, account=self.account, taggit=False, invalidate=True), self.mine
        )

    def test_fetch_logs_the_model_class_name(self):
        """The uncached lookups log the model's class name, not its metaclass's."""
        with patch("smarter.apps.core.account.models.metadata_with_ownership.lookups.logger") as logger:
            Secret._fetch_by_name_and_user_profile(
                name=self.name, user_profile_id=self.non_admin_user_profile.pk, taggit=False, class_name="Secret"
            )
            Secret._fetch_by_name_and_account(
                name=self.name, account_id=self.account.pk, taggit=False, class_name="Secret"
            )
        logged_class_names = [debug_call.args[1] for debug_call in logger.debug.call_args_list]
        self.assertEqual(logged_class_names, [Secret.__name__, Secret.__name__])

    def test_get_cached_objects(self):
        secrets = Secret.get_cached_objects(user_profile=self.non_admin_user_profile, invalidate=True)
        self.assertIn(self.mine, secrets)
        secrets = Secret.get_cached_objects(user_profile=self.non_admin_user_profile, invalidate=True, taggit=False)
        self.assertIn(self.mine, secrets)

    def test_clone(self):
        """Test that a clone has a new name, its owner may change, and an unnamed clone is suffixed."""
        clone = self.mine.clone(new_name=f"{self.name}_clone", user_profile=self.user_profile)
        assert isinstance(clone, Secret)
        self.addCleanup(Secret.objects.filter(pk=clone.pk).delete)
        self.assertEqual((clone.name, clone.user_profile), (f"{self.name}_clone", self.user_profile))
        self.assertEqual(clone.encrypted_value, self.mine.encrypted_value)
        unnamed = self.mine.clone()
        self.addCleanup(Secret.objects.filter(pk=unnamed.pk).delete)
        self.assertTrue(unnamed.name.startswith(self.name))
        self.assertNotEqual(unnamed.pk, self.mine.pk)
        self.assertIn(self.name, str(self.mine))
        self.assertIn(self.name, repr(self.mine))

    def test_save_invalidates_cache(self):
        self.assertEqual(Secret.get_cached_object(pk=self.mine.pk).description, self.mine.description)
        self.mine.description = "changed"
        self.mine.save()
        self.assertEqual(Secret.get_cached_object(pk=self.mine.pk).description, "changed")

    def test_delete_removes_the_cached_copies(self):
        """A deleted resource can't be found in the cache any more, however it was cached, and whatever deleted it."""
        owner = self.non_admin_user_profile
        lookups: dict[str, dict] = {
            "pk": {"pk": self.mine.pk},
            "name and owner": {"name": self.name, "user_profile": owner},
            "name and account": {"name": self.name, "account": self.account},
            "name": {"name": self.name},
        }
        for lookup in lookups.values():
            self.assertEqual(Secret.get_cached_object(**lookup), self.mine)
        self.assertIn(self.mine, Secret.get_cached_objects(user_profile=owner))

        # a queryset's delete() doesn't call the model's own.
        Secret.objects.filter(pk=self.mine.pk).delete()

        for description, lookup in lookups.items():
            with self.subTest(lookup=description), self.assertRaises(Secret.DoesNotExist):
                Secret.get_cached_object(**lookup)
        self.assertNotIn(self.mine, Secret.get_cached_objects(user_profile=owner))

    def test_drop_cached_copies_reads_no_resource(self):
        """Dropping the copies doesn't read the owner's resources, which the deletion of many would repeat."""
        with (
            patch.object(Secret, "_owned_object_queryset") as owned_object_queryset,
            patch.object(Secret, "get_cached_object") as get_cached_object,
        ):
            self.mine.drop_cached_copies()
        owned_object_queryset.assert_not_called()
        get_cached_object.assert_not_called()

    def test_has_concrete_parent(self):
        """A model that extends another's table has a concrete parent; one that combines abstract models has none."""
        self.assertFalse(Secret.has_concrete_parent())
        self.assertFalse(LLMClient.has_concrete_parent())
        self.assertTrue(SqlConnection.has_concrete_parent())

    def test_save_a_name_that_another_user_of_the_account_owns(self):
        """Names are unique per user profile, so two users of one account may each own one, and save it (#1132)."""
        theirs = self.secret(self.user_profile, self.name)
        self.mine.description = "changed"
        self.mine.save()
        self.assertEqual(Secret.objects.get(pk=self.mine.pk).description, "changed")
        theirs.description = "changed too"
        theirs.save()
        self.assertEqual(Secret.objects.get(pk=theirs.pk).description, "changed too")
        # the lookup by name and account can't choose between them.
        with self.assertRaises(SmarterValueError):
            Secret.get_cached_object(name=self.name, account=self.account, invalidate=True)

    def test_user_without_profiles_has_no_permissions(self):
        """A user who has no user profile can read, and owns, nothing."""
        user = User.objects.create(username=f"test_no_profile_{self.hash_suffix}")
        self.addCleanup(user.delete)
        everything = Secret.objects.all()
        assert isinstance(everything, SecretQuerySet)
        self.assertFalse(everything.with_read_permission_for(user).exists())
        self.assertFalse(everything.with_ownership_permission_for(user).exists())

    def test_authorize_a_resource_that_is_not_billable(self):
        with (
            patch.object(Secret, "is_billable_resource", new_callable=PropertyMock, return_value=False),
            patch("smarter.apps.core.account.models.metadata_with_ownership.model.charge_authorization") as charge,
        ):
            self.mine.authorize()
        charge.assert_not_called()

    def test_get_cached_object_by_session_key_needs_the_field(self):
        with self.assertRaises(SmarterValueError):
            Secret.get_cached_object(session_key="0" * 64)

    def test_second_unnamed_clone_is_numbered(self):
        first = self.mine.clone()
        self.addCleanup(Secret.objects.filter(pk=first.pk).delete)
        second = self.mine.clone()
        self.addCleanup(Secret.objects.filter(pk=second.pk).delete)
        self.assertNotEqual(first.name, second.name)

    def test_save_ignores_lookups_that_find_nothing(self):
        with (
            patch.object(Secret, "get_cached_object", side_effect=[None, Secret.DoesNotExist, Secret.DoesNotExist]),
            patch.object(Secret, "get_cached_objects", side_effect=Secret.DoesNotExist),
        ):
            self.mine.description = "saved"
            self.mine.save()
        self.assertEqual(Secret.objects.get(pk=self.mine.pk).description, "saved")
