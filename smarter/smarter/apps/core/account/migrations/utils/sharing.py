"""The data step of the migrations that add ``MetaDataWithOwnershipModel.sharing`` to each app's resources."""

from django.db import migrations

from smarter.common.const import SMARTER_ACCOUNT_NUMBER

SHARED = "shared"
"""The value of ``MetaDataWithOwnershipModel.SharingChoices.SHARED`` when these migrations were written."""


def share_smarter_resources(app_label: str, *model_names: str) -> migrations.RunPython:
    """
    Return the migration step that shares the Smarter account's resources with every account, as before.

    :param app_label: The app of the models.
    :param model_names: The models, whose ``sharing`` field an earlier step of the migration added.
    :returns: The step. Its reverse does nothing, because reversing the migration drops the field.
    """

    # pylint: disable=W0613
    def forward(apps, schema_editor) -> None:
        for model_name in model_names:
            model = apps.get_model(app_label, model_name)
            rows = model.objects.filter(user_profile__account__account_number=SMARTER_ACCOUNT_NUMBER)
            rows.update(sharing=SHARED)

    return migrations.RunPython(forward, migrations.RunPython.noop)


__all__ = ["share_smarter_resources"]
