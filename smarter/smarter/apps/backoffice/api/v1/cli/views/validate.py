"""
The cli api's ``validate`` command, ``/api/v1/cli/validate/``: check a manifest without saving it.

The web console's manifest editor calls it as the user edits a manifest, to show its errors.
"""

from http import HTTPStatus

from smarter.apps.backoffice.api.v1.cli.brokers import Brokers
from smarter.apps.backoffice.api.v1.cli.validation import validate_manifest
from smarter.apps.core.journal.enum import SmarterJournalCliCommands
from smarter.apps.core.journal.http import SmarterJournaledJsonResponse

from .base import CliBaseApiView


class ApiV1CliValidateApiView(CliBaseApiView):
    """
    Validate the manifest in the request's body against the Pydantic model of its kind.

    It is the validation that ``apply`` does first, so it reports the errors for which ``apply`` would refuse the
    manifest. The response's data says whether the manifest is ``valid``, and lists its ``errors``. An invalid manifest
    is a successful validation, so the status is 200 either way:

    .. code-block:: json

        {
          "valid": false,
          "errors": [
            {
              "loc": ["spec", "config", "stage"],
              "message": "Field required",
              "type": "missing"
            }
          ]
        }
    """

    @property
    def formatted_class_name(self) -> str:
        """Return the view's class name, as log and error messages show it."""
        inherited_class = super().formatted_class_name
        this_class = f".{ApiV1CliValidateApiView.__name__}[{id(self)}]"
        return f"{inherited_class}{self.formatted_text(this_class)}"

    def post(self, request, *args, **kwargs):
        """
        Validate the manifest in the request body against its kind's model, without saving it.

        :param request: The request, whose body is a YAML or JSON manifest.
        :returns: The journaled json response.
        """
        manifest = self.manifest_data
        kind = manifest.get("kind") if isinstance(manifest, dict) else None
        validation = validate_manifest(manifest)
        errors = validation.errors

        command = SmarterJournalCliCommands.VALIDATE
        message = "Manifest is valid" if not errors else f"Manifest has {len(errors)} error(s)"
        return SmarterJournaledJsonResponse(
            request=request,
            data={
                "data": validation.model_dump(mode="json"),
                "message": message,
            },
            thing=Brokers.get_broker_kind(kind) if isinstance(kind, str) else None,
            command=command,
            status=HTTPStatus.OK.value,
            safe=False,
        )
