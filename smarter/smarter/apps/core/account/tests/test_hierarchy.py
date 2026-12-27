"""
Test the account tree and the sharing of resources in it, :mod:`smarter.apps.core.account.hierarchy.sharing`.

The tree is a small organization, as in ADR-036's worked example::

    Smarter (the root, shares with everyone)
    ├── Corp            shares nothing
    │   ├── IT          shares with Corp's subtree
    │   └── HR          shares nothing
    └── Outsider        another company, shares nothing

The resources are Secrets, read through the generic permission queryset. Secret's own queryset hides other users'
secrets, as :mod:`smarter.apps.core.account.tests.test_metadata_with_ownership` explains.
"""

from django.utils.crypto import get_random_string

from smarter.apps.core.account.hierarchy.sharing import (
    ancestor_ids,
    descendant_ids,
    readable_account_ids,
    resolve_by_name,
    resolve_by_name_or_none,
    root_account_id,
    shared_resources_boundary,
)
from smarter.apps.core.account.models import Account, User, UserProfile
from smarter.apps.core.account.models.metadata_with_ownership import (
    SmarterQuerySetWithPermissions,
)
from smarter.apps.core.secret.models import Secret
from smarter.common.const import SMARTER_ACCOUNT_NUMBER
from smarter.common.exceptions import SmarterValueError
from smarter.lib.unittest.base_classes import SmarterTestBase

from .factories import mortal_user_factory


class TestAccountHierarchy(SmarterTestBase):
    """
    Test which accounts read the resources that another account shares, and which trees are refused.

    An account shares with its own subtree, or with that of one of its ancestors, never sideways or upward. A name
    resolves to the nearest account's resource: the account's own, then those of the accounts that share with it, then
    the Smarter account's. An account may refuse shared resources, except the Smarter account's. A change of the tree
    takes effect immediately, although the lookups are cached. The class creates the tree of the module's docstring,
    :meth:`secret` creates a resource in one of its accounts, and :meth:`refuse_shared` makes an account refuse shared
    resources until the test ends.
    """

    corp: Account
    it: Account
    hr: Account
    outsider: Account
    corp_profile: UserProfile
    it_profile: UserProfile
    hr_profile: UserProfile
    outsider_profile: UserProfile

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        _, cls.corp, cls.corp_profile = mortal_user_factory()
        _, cls.it, cls.it_profile = mortal_user_factory()
        _, cls.hr, cls.hr_profile = mortal_user_factory()
        _, cls.outsider, cls.outsider_profile = mortal_user_factory()

        cls.it.parent = cls.corp
        cls.it.share_scope = cls.corp
        cls.it.save()
        cls.hr.parent = cls.corp
        cls.hr.save()

    @classmethod
    def tearDownClass(cls):
        profiles = [cls.corp_profile, cls.it_profile, cls.hr_profile, cls.outsider_profile]
        for profile in profiles:
            user = profile.user
            profile.delete()
            User.objects.filter(pk=user.pk).delete()
        # children first: a parent with children is protected.
        for account in [cls.it, cls.hr, cls.corp, cls.outsider]:
            Account.objects.filter(pk=account.pk).delete()
        super().tearDownClass()

    def setUp(self):
        super().setUp()
        self.name = f"test_hierarchy_{get_random_string(8).lower()}"
        self.readable: SmarterQuerySetWithPermissions[Secret] = SmarterQuerySetWithPermissions(Secret)

    def secret(self, user_profile: UserProfile, name: str) -> Secret:
        """Create a secret that the test deletes afterwards."""
        secret = Secret.objects.create(
            user_profile=user_profile, name=name, encrypted_value=Secret.encrypt("v"), sharing="shared"
        )
        self.addCleanup(Secret.objects.filter(pk=secret.pk).delete)
        return secret

    def reload(self, account: Account) -> Account:
        """Return the account as it is in the database."""
        return Account.objects.get(pk=account.pk)

    def test_root_shares_with_everyone(self):
        """Test that the Smarter account is the root, and shares with itself."""
        root = Account.objects.get(account_number=SMARTER_ACCOUNT_NUMBER)
        self.assertTrue(root.is_root)
        self.assertIsNone(root.parent_id)  # type: ignore[attr-defined]
        self.assertEqual(root.share_scope_id, root.pk)  # type: ignore[attr-defined]
        self.assertEqual(root_account_id(), root.pk)
        self.assertFalse(self.corp.is_root)

    def test_ancestor_ids(self):
        """Test that an account's ancestors end with the root, also when its parent is null."""
        root_id = root_account_id()
        self.assertEqual(ancestor_ids(self.hr.pk), [self.hr.pk, self.corp.pk, root_id])
        self.assertEqual(ancestor_ids(self.outsider.pk), [self.outsider.pk, root_id])
        self.assertEqual(ancestor_ids(root_id), [root_id])  # type: ignore[arg-type]

    def test_ancestor_ids_refuses_a_cycle(self):
        """A cycle that a direct database edit made is reported, rather than followed forever."""
        Account.objects.filter(pk=self.corp.pk).update(parent=self.hr)
        self.addCleanup(Account.objects.filter(pk=self.corp.pk).update, parent=None)
        with self.assertRaises(ValueError):
            ancestor_ids(self.hr.pk)

    def test_descendant_ids(self):
        """Test that an account's descendants are its subtree, without itself; every other account, for the root."""
        self.assertEqual(sorted(descendant_ids(self.corp.pk)), sorted([self.it.pk, self.hr.pk]))
        self.assertEqual(descendant_ids(self.hr.pk), [])
        root_id = root_account_id()
        under_root = descendant_ids(root_id)  # type: ignore[arg-type]
        self.assertNotIn(root_id, under_root)
        for account in (self.corp, self.it, self.hr, self.outsider):
            self.assertIn(account.pk, under_root)

    def test_descendant_ids_at_any_depth(self):
        """Test that grandchildren are included, and that a cycle ends."""
        Account.objects.filter(pk=self.outsider.pk).update(parent=self.hr)
        self.addCleanup(Account.objects.filter(pk=self.outsider.pk).update, parent=None)
        self.assertEqual(descendant_ids(self.corp.pk)[-1], self.outsider.pk)
        Account.objects.filter(pk=self.corp.pk).update(parent=self.outsider)
        self.addCleanup(Account.objects.filter(pk=self.corp.pk).update, parent=None)
        self.assertEqual(len(descendant_ids(self.corp.pk)), 3)

    def test_readable_account_ids(self):
        """Test that each account reads itself first, then the nearest sharing accounts, then the root."""
        root_id = root_account_id()
        hr_readable = readable_account_ids(self.hr.pk)
        self.assertEqual(hr_readable[:2], (self.hr.pk, self.it.pk))
        self.assertEqual(hr_readable[-1], root_id)
        self.assertEqual(readable_account_ids(self.corp.pk)[:2], (self.corp.pk, self.it.pk))
        self.assertNotIn(self.it.pk, readable_account_ids(self.outsider.pk))
        self.assertIn(root_id, readable_account_ids(self.outsider.pk))
        # IT reads its own resources once, though it shares with its own ancestor.
        self.assertEqual(readable_account_ids(self.it.pk).count(self.it.pk), 1)

    def test_read_rule(self):
        """Test that shared resources reach the subtree only, and that nothing is shared upward."""
        it_secret = self.secret(self.it_profile, self.name)
        hr_secret = self.secret(self.hr_profile, f"{self.name}_hr")

        self.assertIn(it_secret, self.readable.with_read_permission_for(self.hr_profile.user))
        self.assertIn(it_secret, self.readable.with_read_permission_for(self.corp_profile.user))
        self.assertNotIn(it_secret, self.readable.with_read_permission_for(self.outsider_profile.user))

        self.assertNotIn(hr_secret, self.readable.with_read_permission_for(self.corp_profile.user))
        self.assertNotIn(hr_secret, self.readable.with_read_permission_for(self.it_profile.user))
        self.assertIn(hr_secret, self.readable.with_read_permission_for(self.hr_profile.user))

    def test_resolve_by_name_nearest_wins(self):
        """A department's own resource takes precedence over a shared one of the same name."""
        it_secret = self.secret(self.it_profile, self.name)
        hr_secret = self.secret(self.hr_profile, self.name)

        self.assertEqual(resolve_by_name(self.readable, self.name, self.hr_profile), hr_secret)
        self.assertEqual(resolve_by_name(self.readable, self.name, self.corp_profile), it_secret)

        Secret.objects.filter(pk=hr_secret.pk).delete()
        self.assertEqual(resolve_by_name(self.readable, self.name, self.hr_profile), it_secret)

    def test_resolve_by_name_not_shared(self):
        """Test that another company can't resolve a resource that isn't shared with it."""
        self.secret(self.it_profile, self.name)
        with self.assertRaises(Secret.DoesNotExist):
            resolve_by_name(self.readable, self.name, self.outsider_profile)

    def test_resolve_by_name_or_none(self):
        """``resolve_by_name_or_none()`` returns None where ``resolve_by_name()`` raises, else the same resource."""
        it_secret = self.secret(self.it_profile, self.name)
        self.assertEqual(resolve_by_name_or_none(self.readable, self.name, self.hr_profile), it_secret)
        self.assertIsNone(resolve_by_name_or_none(self.readable, self.name, self.outsider_profile))

    def test_resolve_by_name_follows_the_tree_only(self):
        """Test that resolution ignores what the user reads through superuser status or other profiles."""
        self.secret(self.it_profile, self.name)
        outsider_user = self.outsider_profile.user
        # the outsider also belongs to IT, and is a superuser: neither reaches their outside account's resources.
        it_membership = UserProfile.objects.create(user=outsider_user, account=self.it, name=f"{self.name}_member")
        self.addCleanup(UserProfile.objects.filter(pk=it_membership.pk).delete)
        User.objects.filter(pk=outsider_user.pk).update(is_superuser=True)
        self.addCleanup(User.objects.filter(pk=outsider_user.pk).update, is_superuser=False)
        outsider_profile = UserProfile.objects.select_related("user").get(pk=self.outsider_profile.pk)

        self.assertTrue(self.readable.with_read_permission_for(outsider_profile.user).filter(name=self.name).exists())
        with self.assertRaises(Secret.DoesNotExist):
            resolve_by_name(self.readable, self.name, outsider_profile)

    def test_change_of_share_scope_invalidates(self):
        """An account that stops sharing is no longer read, although the lookup is cached."""
        it_secret = self.secret(self.it_profile, self.name)
        self.assertIn(it_secret, self.readable.with_read_permission_for(self.hr_profile.user))

        it = self.reload(self.it)
        it.share_scope = None
        it.save()
        self.addCleanup(self.share_it_with_corp)
        self.assertNotIn(self.it.pk, readable_account_ids(self.hr.pk))
        self.assertNotIn(it_secret, self.readable.with_read_permission_for(self.hr_profile.user))

    def share_it_with_corp(self):
        """Restore IT's sharing."""
        it = self.reload(self.it)
        it.share_scope = self.corp
        it.save()

    def test_delete_of_sharing_account_invalidates(self):
        """Test that deleting an account that shares removes it from the readable accounts."""
        _, facilities, facilities_profile = mortal_user_factory()
        facilities.parent = self.corp
        facilities.share_scope = self.corp
        facilities.save()
        self.assertIn(facilities.pk, readable_account_ids(self.hr.pk))

        user = facilities_profile.user
        facilities_profile.delete()
        user.delete()
        facilities_pk = facilities.pk
        facilities.delete()
        self.assertNotIn(facilities_pk, readable_account_ids(self.hr.pk))

    def refuse_shared(self, account: Account):
        """Turn an account's ``use_shared_resources`` off until the test ends."""

        def set_use(use: bool):
            fresh = self.reload(account)
            fresh.use_shared_resources = use
            fresh.save()

        set_use(False)
        self.addCleanup(set_use, True)

    def test_an_account_that_uses_no_shared_resources(self):
        """The account loses what its sibling shares, but not the Smarter account's, and still shares its own."""
        root_id = root_account_id()
        secret = self.secret(self.it_profile, self.name)
        self.assertEqual(readable_account_ids(self.hr.pk), (self.hr.pk, self.it.pk, root_id))
        self.refuse_shared(self.hr)
        self.assertEqual(readable_account_ids(self.hr.pk), (self.hr.pk, root_id))
        self.assertFalse(self.readable.with_read_permission_for(self.hr_profile.user).filter(pk=secret.pk).exists())
        self.assertIsNone(resolve_by_name_or_none(self.readable, self.name, self.hr_profile))
        # nobody else is affected.
        self.assertIn(self.it.pk, readable_account_ids(self.corp.pk))
        self.refuse_shared(self.it)
        self.assertIn(self.it.pk, readable_account_ids(self.corp.pk))

    def test_the_accounts_under_one_that_uses_no_shared_resources(self):
        """They lose what is shared from outside that account's subtree, and keep what is shared within it."""
        root_id = root_account_id()
        team = Account.objects.create(company_name=f"{self.name} team", parent=self.hr)
        self.addCleanup(Account.objects.filter(pk=team.pk).delete)
        # shares with the whole company, from within HR.
        desk = Account.objects.create(company_name=f"{self.name} desk", parent=self.hr, share_scope=self.corp)
        self.addCleanup(Account.objects.filter(pk=desk.pk).delete)
        self.assertEqual(set(readable_account_ids(team.pk)), {team.pk, desk.pk, self.it.pk, root_id})
        self.refuse_shared(self.hr)
        self.assertEqual(readable_account_ids(team.pk), (team.pk, desk.pk, root_id))
        self.assertEqual(readable_account_ids(self.hr.pk), (self.hr.pk, desk.pk, root_id))
        # the nearest one that refuses is the strictest.
        self.refuse_shared(team)
        self.assertEqual(readable_account_ids(team.pk), (team.pk, root_id))

    def test_another_account_that_shares_with_the_whole_platform(self):
        """Only the Smarter account's resources are always shared."""
        self.outsider.share_scope = Account.objects.get(account_number=SMARTER_ACCOUNT_NUMBER)
        self.outsider.save()
        self.addCleanup(self.restore_outsider)
        self.assertIn(self.outsider.pk, readable_account_ids(self.hr.pk))
        self.refuse_shared(self.hr)
        self.assertNotIn(self.outsider.pk, readable_account_ids(self.hr.pk))

    def restore_outsider(self):
        """Stop the outsider's sharing."""
        self.outsider.share_scope = None
        self.outsider.save()

    def test_root_can_not_refuse(self):
        """Every account is under the root, so it can't refuse shared resources, even by a direct database edit."""
        root = Account.objects.get(account_number=SMARTER_ACCOUNT_NUMBER)
        root.use_shared_resources = False
        with self.assertRaisesRegex(SmarterValueError, "can't refuse shared resources"):
            root.save()
        Account.objects.filter(pk=root.pk).update(use_shared_resources=False)
        self.addCleanup(Account.objects.filter(pk=root.pk).update, use_shared_resources=True)
        self.assertIsNone(shared_resources_boundary([self.hr.pk, root.pk]))

    def test_share_scope_must_be_self_or_ancestor(self):
        """Test that an account can't share with a sibling's subtree, or with another company."""
        hr = self.reload(self.hr)
        hr.share_scope = self.it
        with self.assertRaises(SmarterValueError):
            hr.save()
        hr.share_scope = self.outsider
        with self.assertRaises(SmarterValueError):
            hr.save()

    def test_share_scope_may_be_self_or_root(self):
        """Test that an account may share with its own subtree, or with every account under the root."""
        hr = self.reload(self.hr)
        self.addCleanup(Account.objects.filter(pk=self.hr.pk).update, share_scope=None)
        hr.share_scope = hr
        hr.save()
        hr.share_scope = Account.objects.get(account_number=SMARTER_ACCOUNT_NUMBER)
        hr.save()
        self.assertIn(self.hr.pk, readable_account_ids(self.outsider.pk))
        hr.share_scope = None
        hr.save()

    def test_no_cycles(self):
        """Test that an account can't be its own parent, or its descendant's child."""
        corp = self.reload(self.corp)
        corp.parent = corp
        with self.assertRaises(SmarterValueError):
            corp.save()
        corp.parent = self.hr
        with self.assertRaises(SmarterValueError):
            corp.save()

    def test_root_always_shares_with_everyone(self):
        """Test that saving the root without a share_scope makes it share with itself again."""
        root = Account.objects.get(account_number=SMARTER_ACCOUNT_NUMBER)
        self.addCleanup(Account.objects.filter(pk=root.pk).update, share_scope_id=root.pk)
        root.share_scope = None
        root.save()
        self.assertEqual(root.share_scope_id, root.pk)  # type: ignore[attr-defined]
        self.assertEqual(self.reload(root).share_scope_id, root.pk)  # type: ignore[attr-defined]

    def test_save_under_a_cycle_is_refused(self):
        """Test that an account can't be moved under a part of the tree that a direct database edit broke."""
        Account.objects.filter(pk=self.corp.pk).update(parent=self.hr)
        self.addCleanup(Account.objects.filter(pk=self.corp.pk).update, parent=None)
        outsider = self.reload(self.outsider)
        outsider.parent = self.hr
        with self.assertRaisesRegex(SmarterValueError, "cycle"):
            outsider.save()

    def test_root_has_no_parent(self):
        """Test that the root can't be moved under another account."""
        root = Account.objects.get(account_number=SMARTER_ACCOUNT_NUMBER)
        root.parent = self.corp
        with self.assertRaises(SmarterValueError):
            root.save()

    def test_hierarchy_changed(self):
        """Test which saves change the tree."""
        corp = self.reload(self.corp)
        self.assertFalse(corp.hierarchy_changed(self.reload(self.corp)))
        corp.parent = self.outsider
        self.assertTrue(corp.hierarchy_changed(self.reload(self.corp)))
        self.assertTrue(self.reload(self.it).hierarchy_changed(None))
        self.assertFalse(self.reload(self.outsider).hierarchy_changed(None))
