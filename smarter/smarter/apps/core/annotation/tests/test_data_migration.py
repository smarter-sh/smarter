"""Test the data migration that copies annotations from JSON columns to rows, and its reverse."""

from types import SimpleNamespace
from unittest.mock import MagicMock

from django.contrib.contenttypes.models import ContentType
from django.db import migrations

from smarter.apps.core.annotation.data_migration import copy_annotations_to_rows
from smarter.apps.core.annotation.models import Annotation
from smarter.lib.unittest.base_classes import SmarterTestBase


class FakeApps:
    """
    Stand in for the ``apps`` that Django passes to a migration, with a legacy model whose column holds given values.

    The ``annotations`` columns that the migration reads no longer exist, so :attr:`legacy`, a mock, supplies them. A
    test creates one, passes it to the migration's functions, and reads from the mock what the reverse migration wrote.

    The Annotation model is the real one. Its rows are stored under the content type of Annotation itself, which no
    resource uses, so the test can't change the annotations of a real resource.

    :param rows: The primary key and the ``annotations`` value of each legacy row. They can be read once, so a test that
        runs the migration again must supply them again.
    """

    def __init__(self, rows: list[tuple[int, object]]):
        self.legacy = MagicMock()
        self.legacy.objects.values_list.return_value.iterator.return_value = iter(rows)
        self.content_type = ContentType.objects.get_for_model(Annotation)
        self.content_types = SimpleNamespace(objects=SimpleNamespace(get_for_model=lambda model: self.content_type))

    def get_model(self, app_label: str, model_name: str):
        """Return the real Annotation model, the fake content types, or the legacy model for any other app."""
        if app_label == "annotation":
            return Annotation
        if app_label == "contenttypes":
            return self.content_types
        return self.legacy


class TestDataMigration(SmarterTestBase):
    """
    Test the migration that copies annotations from each model's JSON column to rows, and its reverse.

    The JSON columns no longer exist, so :class:`FakeApps` stands in for the migration's app registry: it supplies
    legacy rows in each shape that the column could hold. The Annotation rows that the migration writes are real, and
    :meth:`tearDown` deletes them.
    """

    def tearDown(self):
        Annotation.objects.filter(content_type=ContentType.objects.get_for_model(Annotation)).delete()
        super().tearDown()

    def test_forward_and_reverse(self):
        """Test that legacy values are copied, a second run duplicates no rows, and the reverse restores a list."""
        rows: list[tuple[int, object]] = [
            (1, [{"smarter.sh/tests/purpose": "x"}, {"smarter.sh/tests/active": True}]),
            (2, {"acme.com/id": "A-1"}),
            (3, None),
            (4, "not json"),
            (5, [{"Bad Key": "x"}, {"acme.com/list": [1, 2]}]),
        ]
        operation = copy_annotations_to_rows("legacy", "legacymodel")
        self.assertIsInstance(operation, migrations.RunPython)
        apps = FakeApps(rows)
        # FakeApps stands in for the migration's StateApps, and the operation uses no schema editor
        operation.code(apps, None)  # type: ignore[arg-type]
        apps.legacy.objects.values_list.return_value.iterator.return_value = iter(rows)
        operation.code(apps, None)  # type: ignore[arg-type]

        stored = Annotation.objects.filter(content_type=apps.content_type).order_by("object_id", "key")
        self.assertEqual(
            [(row.object_id, row.key, row.prefix, row.value) for row in stored],
            [
                ("1", "smarter.sh/tests/active", "smarter.sh", "true"),
                ("1", "smarter.sh/tests/purpose", "smarter.sh", "x"),
                ("2", "acme.com/id", "acme.com", "A-1"),
                ("5", "acme.com/list", "acme.com", "[1, 2]"),
            ],
        )

        reverse_code = operation.reverse_code
        assert reverse_code is not None
        reverse_code(apps, None)  # type: ignore[arg-type]
        pks = [call.kwargs["pk"] for call in apps.legacy.objects.filter.call_args_list]
        values = [call.kwargs["annotations"] for call in apps.legacy.objects.filter.return_value.update.call_args_list]
        self.assertEqual(
            dict(zip(pks, values)),
            {
                "1": [{"smarter.sh/tests/purpose": "x"}, {"smarter.sh/tests/active": "true"}],
                "2": [{"acme.com/id": "A-1"}],
                "5": [{"acme.com/list": "[1, 2]"}],
            },
        )
        self.assertFalse(Annotation.objects.filter(content_type=apps.content_type).exists())
