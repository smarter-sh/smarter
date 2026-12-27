"""
The data migration that moves annotations out of the JSON column of each model into Annotation rows.

``MetaDataModel.annotations`` used to be a JSON column of every resource's table, which held a list of one-key maps.
Such a column can't be searched efficiently across every kind of resource, as
:class:`smarter.apps.core.annotation.models.Annotation` rows can. Each app that owned such a table has an
``annotation_rows`` migration, which copies the column's contents into rows, and then removes the column. The migrations
share the copy, :func:`copy_annotations_to_rows`.

For example, the Secret app's migration runs these operations::

    copy_annotations_to_rows("secret", "secret"),
    migrations.RemoveField(model_name="secret", name="annotations"),

A resource whose column held ``[{"acme.com/crm-account-id": "A-10042"}]`` then has one row with that key and value.

.. note::

    This is a one-time migration, for upgrading a platform from Smarter 0.37 to the latest stable release. Once every
    platform has upgraded, it has nothing left to do. Nothing outside those ``annotation_rows`` migrations should call
    it.
"""

from collections.abc import Callable

from django.db import migrations

from .validation import (
    SmarterAnnotationError,
    normalize_annotations,
    split_annotation_key,
)

MigrationFunction = Callable[[object, object], None]
"""The signature of a ``RunPython`` function: ``(apps, schema_editor)``."""

BATCH_SIZE = 1000


def _forward(app_label: str, model_names: tuple[str, ...]) -> MigrationFunction:
    # pylint: disable=W0613
    """
    Return the function that copies the ``annotations`` column of models into rows.

    :param app_label: The app's label, e.g. ``llmclient``.
    :param model_names: The models whose table has the column.
    :returns: The forward function, for ``RunPython``.
    """

    def forward(apps, schema_editor) -> None:
        """
        Copy each resource's annotations into rows, after deleting any rows that the models already have.

        MariaDB can't roll back a migration that failed partway, so the migration may run again. Deleting the rows first
        prevents duplicates. A resource whose column can't be read as annotations at all is skipped.

        :param apps: The migration's historical app registry.
        :param schema_editor: The schema editor. It is not used.
        """
        annotation_model = apps.get_model("annotation", "Annotation")
        content_type_model = apps.get_model("contenttypes", "ContentType")
        for model_name in model_names:
            model = apps.get_model(app_label, model_name)
            content_type = content_type_model.objects.get_for_model(model)
            # MariaDB commits DDL immediately, so this migration may run again after a partial failure.
            annotation_model.objects.filter(content_type=content_type).delete()
            rows = []
            for pk, value in model.objects.values_list("pk", "annotations").iterator():
                try:
                    annotations = normalize_annotations(value, lenient=True)
                except SmarterAnnotationError:
                    continue
                for key, item_value in annotations.items():
                    rows.append(
                        annotation_model(
                            content_type=content_type,
                            object_id=str(pk),
                            key=key,
                            prefix=split_annotation_key(key)[0] or "",
                            value=item_value,
                        )
                    )
            annotation_model.objects.bulk_create(rows, batch_size=BATCH_SIZE)

    return forward


def _reverse(app_label: str, model_names: tuple[str, ...]) -> MigrationFunction:
    # pylint: disable=W0613
    """
    Return the function that copies the rows of models back into their ``annotations`` column.

    :param app_label: The app's label, e.g. ``llmclient``.
    :param model_names: The models whose table has the column.
    :returns: The reverse function, for ``RunPython``.
    """

    def reverse(apps, schema_editor) -> None:
        """
        Write each resource's rows into its column, as a list of one-key maps, and then delete the rows.

        :param apps: The migration's historical app registry.
        :param schema_editor: The schema editor. It is not used.
        """
        annotation_model = apps.get_model("annotation", "Annotation")
        content_type_model = apps.get_model("contenttypes", "ContentType")
        for model_name in model_names:
            model = apps.get_model(app_label, model_name)
            content_type = content_type_model.objects.get_for_model(model)
            rows = annotation_model.objects.filter(content_type=content_type).order_by("object_id", "id")
            by_object: dict[str, list[dict[str, str]]] = {}
            for row in rows.iterator():
                by_object.setdefault(row.object_id, []).append({row.key: row.value})
            for pk, annotations in by_object.items():
                model.objects.filter(pk=pk).update(annotations=annotations)
            rows.delete()

    return reverse


def copy_annotations_to_rows(app_label: str, *model_names: str) -> migrations.RunPython:
    """
    Return the ``RunPython`` operation that copies the ``annotations`` column of models into Annotation rows.

    It must come before the ``RemoveField`` operations of the same migration. The values were never validated, so they
    are converted leniently: an invalid key is skipped, a repeated key keeps its last value, and a list or dict value is
    stored as a JSON string. Reversing the operation copies the rows back into the column, as a list of one-key maps.

    :param app_label: The app's label, e.g. ``llmclient``.
    :param model_names: The models whose table has the column, e.g. ``LLMClient``.
    :returns: The operation.
    """
    return migrations.RunPython(_forward(app_label, model_names), _reverse(app_label, model_names))


__all__ = ["copy_annotations_to_rows"]
