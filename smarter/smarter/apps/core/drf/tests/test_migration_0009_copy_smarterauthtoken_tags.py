"""Test the drf migration 0009, which copies the tags of API keys from a JSON column to a table, and back."""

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
    """
    Test that the migration copies every value that the JSON column could hold, and that it can be reversed.

    A key's tags used to be a JSON list in the key's own row, which could hold blanks, nulls, duplicates or no list at
    all. The migration must turn any of these into rows of valid tags. It also repairs a key that was saved with an
    empty digest.

    The column no longer exists, so :meth:`historical_apps` stands in for the app registry at the time of the migration,
    with a mock of the key's model. :meth:`forward` runs the migration for a key that :meth:`setUp` creates. The tags
    are real rows, which are deleted after each test.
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
        """
        Return a stand-in for the app registry that Django passes to the migration.

        :param token_model: The mock that takes the place of SmarterAuthToken. The other models are the real ones.
        :returns: The registry, with only ``get_model()``.
        """

        def get_model(app_label: str, model_name: str):
            if model_name == "SmarterAuthToken":
                return token_model
            return apps.get_model(app_label, model_name)

        return SimpleNamespace(get_model=get_model)

    def forward(self, value: object) -> None:
        """
        Run the migration as if the test's key had these tags.

        :param value: The value of the JSON column.
        """
        token_model = MagicMock()
        token_model.objects.values_list.return_value = [(self.token.pk, value)]
        migration.forward(self.historical_apps(token_model), None)

    def test_tag_names(self):
        """A value that isn't a list has no tags; blanks and nulls are skipped, and a long name is shortened."""
        invalid: tuple[object, ...] = (None, "a string", {"a": 1}, [])
        for value in invalid:
            self.assertEqual(migration.tag_names(value), [])
        self.assertEqual(migration.tag_names([" a ", "", None, 1, "x" * 200]), ["a", "1", "x" * 100])

    def test_forward(self):
        """Names that differ only in case are one tag, names with the same slug are two, and a second run adds none."""
        name = f"{self.prefix} one"
        Tag.objects.create(name=name)
        value = [name, name.upper(), f"{self.prefix}-one"]
        for _ in range(2):
            self.forward(value)
            self.assertEqual(self.token.tags_list, sorted([name, f"{self.prefix}-one"]))
        self.assertEqual(Tag.objects.filter(name__istartswith=self.prefix).count(), 2)

    def test_reverse(self):
        """The reverse migration writes the tags back as a JSON list."""
        names = [f"{self.prefix}-a", f"{self.prefix}-b"]
        rows = MagicMock()
        rows.objects.order_by.return_value.values_list.return_value = [(self.token.pk, name) for name in names]
        token_model = MagicMock()
        registry = {"SmarterAuthToken": token_model, "SmarterAuthTokenTag": rows}
        migration.reverse(SimpleNamespace(get_model=lambda app_label, name: registry[name]), None)
        token_model.objects.filter.assert_called_once_with(pk=self.token.pk)
        token_model.objects.filter.return_value.update.assert_called_once_with(tags=names)

    def test_a_tag_row_hides_the_digest(self):
        """The string form of a tag's row has the key's ``key_id``, not its digest."""
        self.token.tags.add(f"{self.prefix}-str")
        row = SmarterAuthTokenTag.objects.get(content_object=self.token)
        self.assertEqual(str(row), f"{self.prefix}-str ({self.token.key_id})")
        self.assertNotIn(self.token.digest, str(row))

    def test_repair_empty_digest(self):
        """A key that was saved with an empty digest gets one and keeps its name, and a second run changes nothing."""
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
