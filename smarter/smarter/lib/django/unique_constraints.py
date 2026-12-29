"""
A migration operation that detects duplicate rows before a unique constraint is added.

If a unique constraint replaces a ``unique_together`` option on the same columns, the existing unique index should
already have prevented duplicates. However, MariaDB commits each schema change immediately. If an earlier migration was
interrupted, the index may be missing, and the table may contain duplicates. ``ALTER TABLE ... ADD CONSTRAINT`` then
fails with an ``IntegrityError`` that doesn't identify all of the rows concerned.

:func:`refuse_duplicates` returns a ``RunPython`` operation, to be placed before the ``AddConstraint`` operations of a
migration. It doesn't modify any data. If the table contains duplicates, it aborts the migration before any schema
change, with an error that specifies the model, the columns and the ids of the rows. The values of the columns aren't
included, since they can be personal data, such as names or email addresses.
"""

from collections.abc import Callable, Sequence

from django.db import migrations
from django.db.models import Count

MigrationFunction = Callable[[object, object], None]
"""The type of a ``RunPython`` function, whose parameters are ``apps`` and ``schema_editor``."""

MAX_GROUPS_IN_ERROR = 10
"""
The maximum number of groups of duplicate rows that the error message lists.

The message also contains the total number of groups.
"""


class SmarterDuplicateRowsError(Exception):
    """
    Raised if a table contains rows that violate a unique constraint that is about to be added.

    The message contains the ids of the rows. The operator must delete or rename the duplicates, and run the migration
    again.
    """


def duplicate_row_ids(model, fields: Sequence[str]) -> list[list[int]]:
    """
    Return the ids of the rows that have identical values in the given fields.

    Rows with a NULL value in any of the fields are ignored, since a unique index in MariaDB permits any number of them.

    :param model: The model, usually the historical model from ``apps.get_model()``.
    :param fields: The names of the fields of the constraint.
    :returns: One list of ids, in ascending order, for each group of duplicate rows.
    """
    rows = model.objects.all()
    for field in fields:
        null_filter = {f"{field}__isnull": False}
        rows = rows.filter(**null_filter)
    grouped = rows.values(*fields).annotate(row_count=Count("pk"))
    duplicate_groups = grouped.filter(row_count__gt=1)

    retval = []
    for group in duplicate_groups:
        same_values = {}
        for field in fields:
            same_values[field] = group[field]
        ids = model.objects.filter(**same_values).order_by("pk").values_list("pk", flat=True)
        retval.append(list(ids))
    return retval


def _forward(app_label: str, model_name: str, fields: tuple[str, ...]) -> MigrationFunction:
    # pylint: disable=W0613
    """
    Create the function that a migration runs, for :func:`refuse_duplicates`.

    :param app_label: The label of the model's app.
    :param model_name: The name of the model.
    :param fields: The names of the fields of the constraint.
    :returns: A ``RunPython`` function that raises :class:`SmarterDuplicateRowsError` if the table contains duplicates.
    """

    def forward(apps, schema_editor) -> None:
        """
        Check the table for duplicates, before the migration adds the unique constraint.

        :param apps: The historical app registry, which Django passes to the function.
        :param schema_editor: Unused.
        :raises SmarterDuplicateRowsError: If rows have the same values. The message lists their ids.
        """
        model = apps.get_model(app_label, model_name)
        groups = duplicate_row_ids(model, fields)
        if not groups:
            return
        shown_groups = groups[:MAX_GROUPS_IN_ERROR]
        field_names = ", ".join(fields)
        message = (
            f"{app_label}.{model_name} has {len(groups)} group(s) of rows with the same ({field_names}), "
            f"which the new unique constraint refuses. The ids of each group: {shown_groups}. "
            "Delete or rename the extra rows, then run the migration again."
        )
        raise SmarterDuplicateRowsError(message)

    return forward


def refuse_duplicates(app_label: str, model_name: str, fields: Sequence[str]) -> migrations.RunPython:
    """
    Return a ``RunPython`` operation that aborts a migration if a table contains duplicate rows.

    Place one operation per constraint before all of the migration's ``AddConstraint`` operations, so that they run
    before any schema change.

    :param app_label: The app label of the model, e.g. ``"secret"``.
    :param model_name: The name of the model, e.g. ``"secret"``.
    :param fields: The names of the fields of the constraint.
    :returns: The operation. Reversing it has no effect.
    :raises SmarterDuplicateRowsError: When the migration runs, if the table contains duplicates.
    """
    forward = _forward(app_label, model_name, tuple(fields))
    operation = migrations.RunPython(forward, migrations.RunPython.noop)
    return operation
