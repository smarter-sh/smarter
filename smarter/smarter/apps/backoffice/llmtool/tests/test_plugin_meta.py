"""Test the cached lookups of :class:`smarter.apps.backoffice.llmtool.models.PluginMeta`."""

from unittest.mock import MagicMock, patch

from smarter.apps.backoffice.llmtool.models import PluginMeta
from smarter.apps.core.account.models import UserProfile
from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.common.exceptions import SmarterValueError

from .base_classes import STATIC_PLUGIN_NAME, PluginAppTestBase


class TestPluginMetaLookups(PluginAppTestBase):
    """Test PluginMeta.get_cached_object() and get_cached_plugins_for_user_profile_id()."""

    def test_get_cached_object_by_plugin_class(self):
        meta = self.static_plugin.plugin_meta
        assert meta is not None
        for invalidate in (True, False):
            found = PluginMeta.get_cached_object(
                invalidate=invalidate, name=meta.name, user_profile=self.user_profile, plugin_class=meta.plugin_class
            )
            assert found is not None
            self.assertEqual(found.pk, meta.pk)
        with self.assertRaises(PluginMeta.DoesNotExist):
            PluginMeta.get_cached_object(
                name="no_such_plugin", user_profile=self.user_profile, plugin_class=meta.plugin_class
            )

    def test_get_cached_object_by_user(self):
        """Test the lookup by the user, or the username, and account, rather than the user profile."""
        meta = self.static_plugin.plugin_meta
        assert meta is not None
        found = PluginMeta.get_cached_object(name=meta.name, user=self.admin_user, account=self.account)
        assert found is not None
        self.assertEqual(found.pk, meta.pk)
        found = PluginMeta.get_cached_object(name=meta.name, username=self.admin_user.username, account=self.account)
        assert found is not None
        self.assertEqual(found.pk, meta.pk)
        found = PluginMeta.get_cached_object(pk=meta.pk)
        assert found is not None
        self.assertEqual(found.pk, meta.pk)

    def test_get_cached_object_by_account_finds_a_members_plugin(self):
        """Test that an account and a name find a plugin of a member who isn't the account's admin.

        A plugin's name is unique in its account. The lookup used to go through the account's admin's profile, so a
        department head's plugin was not found when the head of IT also administered the department, and applying it
        again tried to create it a second time.
        """
        plugin = self.new_static_plugin(
            f"test_member_plugin_{self.hash_suffix}", user_profile=self.non_admin_user_profile
        )
        meta = plugin.plugin_meta
        assert meta is not None
        self.assertNotEqual(UserProfile.admin_for_account(self.account), self.non_admin_user)
        found = PluginMeta.get_cached_object(invalidate=True, name=meta.name, account=self.account)
        assert found is not None
        self.assertEqual(found.pk, meta.pk)

    def test_get_cached_object_requires_pk_or_user(self):
        """Test that a lookup by an unknown username is refused with SmarterValueError."""
        with self.assertRaises(SmarterValueError):
            PluginMeta.get_cached_object(name=STATIC_PLUGIN_NAME, username="no_such_user", account=self.account)

    def test_get_cached_plugins_for_user_profile_id(self):
        """Test that a user's plugins include their account admin's, and that an unknown user profile has none."""
        meta = self.static_plugin.plugin_meta
        assert meta is not None
        for user_profile in (self.user_profile, self.non_admin_user_profile):
            with self.subTest(user_profile=user_profile):
                plugins = PluginMeta.get_cached_plugins_for_user_profile_id(
                    invalidate=True, user_profile_id=user_profile.id
                )
                self.assertIn(meta.pk, [plugin.pk for plugin in plugins])
        self.assertEqual(PluginMeta.get_cached_plugins_for_user_profile_id(user_profile_id=999999999), [])

    def test_kind_properties(self):
        meta = PluginMeta(plugin_class="static")
        self.assertTrue(meta.is_billable_resource)
        self.assertEqual(meta.kind, SAMKinds.STATIC_PLUGIN_V2)
        self.assertEqual(meta.rfc1034_compliant_kind, meta.kind.value.lower())
        with self.assertRaises(SmarterValueError):
            _ = PluginMeta(plugin_class="nope").kind

    def test_get_cached_object_without_a_user_profile_or_pk(self):
        with patch.object(UserProfile, "get_cached_object", side_effect=UserProfile.DoesNotExist):
            with self.assertRaises(SmarterValueError):
                PluginMeta.get_cached_object(name=STATIC_PLUGIN_NAME)

    def test_get_cached_object_without_a_plugin_class(self):
        meta = self.static_plugin.plugin_meta
        assert meta is not None
        found = PluginMeta.get_cached_object(name=meta.name, user_profile=self.user_profile)
        assert found is not None
        self.assertEqual(found.pk, meta.pk)

    def test_get_cached_plugins_when_lookups_fail(self):
        """A failed lookup of the user's, admin's or Smarter's plugins contributes none."""
        with patch.object(PluginMeta, "get_cached_objects", side_effect=PluginMeta.DoesNotExist("nope")) as lookup:
            PluginMeta.get_cached_plugins_for_user_profile_id(invalidate=True, user_profile_id=self.user_profile.id)
        self.assertEqual(lookup.call_count, 3)

    def test_get_cached_plugins_when_the_user_profile_lookup_fails(self):
        """A user profile lookup that raises returns no plugins, rather than an UnboundLocalError."""
        with patch.object(PluginMeta, "_user_profile_for_id", side_effect=RuntimeError("database is down")):
            plugins = PluginMeta.get_cached_plugins_for_user_profile_id(user_profile_id=self.user_profile.id)
        self.assertEqual(plugins, [])

    def test_get_cached_plugins_skips_duplicate_entries(self):
        plugin = MagicMock(id=1)

        def fake_cache_results(*args, **kwargs):
            return lambda fn: lambda *a, **kw: [plugin, plugin]

        with patch("smarter.apps.backoffice.llmtool.models.plugin_meta.cache_results", fake_cache_results):
            plugins = PluginMeta.get_cached_plugins_for_user_profile_id(user_profile_id=self.user_profile.id)
        self.assertEqual(plugins, [plugin])
