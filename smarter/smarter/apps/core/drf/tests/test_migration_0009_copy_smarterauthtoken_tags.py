"""Test the drf migration 0009, which copies API keys' tags from their JSON lists to a table, and back."""

from importlib import import_module
from types import SimpleNamespace
from unittest.mock import MagicMock

from django.apps import apps
from knox.models import AuthToken
from taggit.models import Tag

from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.drf.models import SmarterAuthToken, SmarterAuthTokenTag

# the module's name starts with a digit, so it can't be imported with an import statement.
migration = import_module("smarter.apps.core.drf.migrations.0009_copy_smarterauthtoken_tags")


class TestCopyTags(TestAccountMixin):
    """Test the copy with the values that the JSON column could hold.

    The column itself is gone from the model.
    """

    def setUp(self):
        super().setUp()
        self.token, _ = SmarterAuthToken.objects.create(  # type: ignore[misc]
            user_profile=self.user_profile, name=f"test_0009_{self.hash_suffix}", user=self.admin_user
        )
        self.addCleanup(SmarterAuthToken.objects.filter(pk=self.token.pk).delete)
        self.prefix = f"t0009-{self.hash_suffix}"
        self.addCleanup(Tag.objects.filter(name__istartswith=self.prefix).delete)

    def historical_apps(self, token_model: MagicMock) -> SimpleNamespace:
        """The apps registry of the migration, in which a key's tags were a JSON list."""

        def get_model(app_label: str, model_name: str):
            if model_name == "SmarterAuthToken":
                return token_model
            return apps.get_model(app_label, model_name)

        return SimpleNamespace(get_model=get_model)

    def forward(self, value: object) -> None:
        """Run the migration, with the JSON value in the test's key."""
        token_model = MagicMock()
        token_model.objects.values_list.return_value = [(self.token.pk, value)]
        migration.forward(self.historical_apps(token_model), None)

    def test_tag_names(self):
        """Anything but a list has no tags, and empty, null and too long names are handled."""
        invalid: tuple[object, ...] = (None, "a string", {"a": 1}, [])
        for value in invalid:
            self.assertEqual(migration.tag_names(value), [])
        self.assertEqual(migration.tag_names([" a ", "", None, 1, "x" * 200]), ["a", "1", "x" * 100])

    def test_forward(self):
        """Tags that differ only in case are one tag, names with the same slug are two, and a repeat changes nothing."""
        name = f"{self.prefix} one"
        Tag.objects.create(name=name)
        value = [name, name.upper(), f"{self.prefix}-one"]
        for _ in range(2):
            self.forward(value)
            self.assertEqual(self.token.tags_list, sorted([name, f"{self.prefix}-one"]))
        self.assertEqual(Tag.objects.filter(name__istartswith=self.prefix).count(), 2)

    def test_reverse(self):
        """The tags go back to the JSON list."""
        names = [f"{self.prefix}-a", f"{self.prefix}-b"]
        rows = MagicMock()
        rows.objects.order_by.return_value.values_list.return_value = [(self.token.pk, name) for name in names]
        token_model = MagicMock()
        registry = {"SmarterAuthToken": token_model, "SmarterAuthTokenTag": rows}
        migration.reverse(SimpleNamespace(get_model=lambda app_label, name: registry[name]), None)
        token_model.objects.filter.assert_called_once_with(pk=self.token.pk)
        token_model.objects.filter.return_value.update.assert_called_once_with(tags=names)

    def test_a_tag_row_hides_the_digest(self):
        """A tag row's text names the key by its public id."""
        self.token.tags.add(f"{self.prefix}-str")
        row = SmarterAuthTokenTag.objects.get(content_object=self.token)
        self.assertEqual(str(row), f"{self.prefix}-str ({self.token.key_id})")
        self.assertNotIn(self.token.digest, str(row))

    def test_repair_empty_digest(self):
        """A key with an empty digest, as a manifest used to create, gets one, and keeps its name."""
        name = f"test_0009_empty_{self.hash_suffix}"
        # without the manager's create(), as the broker used to save it.
        empty = SmarterAuthToken(user_profile=self.user_profile, name=name, user=self.admin_user)
        self.addCleanup(SmarterAuthToken.objects.filter(name=name).delete)
        empty.save()
        self.assertEqual(empty.pk, "")
        migration.repair_empty_digest(AuthToken, SmarterAuthToken)
        repaired = SmarterAuthToken.objects.get(name=name)
        self.assertEqual(len(repaired.pk), 128)
        self.assertEqual(repaired.digest, repaired.pk)
        self.assertFalse(AuthToken.objects.filter(pk="").exists())
        # a key that has one is left alone.
        migration.repair_empty_digest(AuthToken, SmarterAuthToken)
        self.assertTrue(SmarterAuthToken.objects.filter(pk=repaired.pk).exists())
