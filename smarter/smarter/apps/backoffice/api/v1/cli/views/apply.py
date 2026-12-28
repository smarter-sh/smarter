# pylint: disable=W0613
"""
The cli api's ``apply`` command, ``/api/v1/cli/apply/``: create or update the resource that a manifest declares.

It is what ``smarter apply -f my-manifest.yaml`` calls.
"""

from http import HTTPStatus

import yaml
from django.core.handlers.asgi import ASGIRequest

from smarter.apps.core.journal.enum import SmarterJournalApiResponseKeys
from smarter.apps.core.journal.http import SmarterJournaledJsonResponse
from smarter.lib import json, logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.manifest.parsing import yaml_error_summary

from .base import APIV1CLIViewBadRequestError, APIV1CLIViewError, CliBaseApiView

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.API_LOGGING, SmarterWaffleSwitches.MANIFEST_LOGGING]
)


class APIV1CLIViewManifestNotFoundError(APIV1CLIViewBadRequestError):
    """The request has no manifest.

    It is answered with a 400.
    """


class APIV1CLIViewManifestMalFormedError(APIV1CLIViewBadRequestError):
    """The request's body is not a manifest: it is not valid YAML, or not an object.

    It is answered with a 400.
    """


class ApiV1CliApplyApiView(CliBaseApiView):
    """
    Create or update the resource that the manifest in the request's body declares.

    The manifest is YAML or JSON. Its ``kind`` chooses the broker, which validates it, checks the user's permissions,
    and saves the resource. The response is JSON, and is journaled.
    """

    @property
    def formatted_class_name(self) -> str:
        """Return the view's class name, as log and error messages show it."""
        inherited_class = super().formatted_class_name
        this_class = f".{ApiV1CliApplyApiView.__name__}[{id(self)}]"
        return f"{inherited_class}{self.formatted_text(this_class)}"

    def raise_for_unparseable_manifest(self, request: ASGIRequest) -> None:
        """
        Raise an error that says what is wrong with the request's body, if it isn't a manifest.

        It does nothing if the body is empty, or can't be read as text.

        :param request: The request.
        :raises APIV1CLIViewManifestMalFormedError: If the body is not valid YAML, or is not a YAML or JSON object.
        """
        try:
            body = request.body.decode("utf-8")
        # pylint: disable=broad-except
        except Exception:
            return
        if not body.strip():
            return
        try:
            parsed = yaml.safe_load(body)
        except yaml.YAMLError as e:
            raise APIV1CLIViewManifestMalFormedError(f"The manifest is not valid YAML: {yaml_error_summary(e)}") from e
        if not isinstance(parsed, dict):
            raise APIV1CLIViewManifestMalFormedError(
                f"The manifest must be a YAML object with apiVersion, kind, metadata and spec, not a {type(parsed).__name__}."
            )

    def post(self, request: ASGIRequest, *args, **kwargs):
        """
        Apply the manifest in the request's body.

        :param request: The request.
        :param args: The url's positional arguments, which are given to the broker.
        :param kwargs: The url's named arguments, which are given to the broker.
        :returns: The broker's journaled JSON response, with its confidential message, if it has one, added.
        :raises APIV1CLIViewManifestNotFoundError: If the request has no manifest.
        :raises APIV1CLIViewManifestMalFormedError: If the request's body is not a manifest.
        :raises APIV1CLIViewError: If the broker could not be created.
        """

        logger.debug(
            "called with request=%s, args=%s, kwargs=%s",
            request,
            args,
            kwargs,
        )

        if not self.manifest_data:
            self.raise_for_unparseable_manifest(request)
            raise APIV1CLIViewManifestNotFoundError("No YAML manifest provided.")

        user = kwargs.pop("user", None)
        account = kwargs.pop("account", None)
        user_profile = kwargs.pop("user_profile", None)
        if self.broker is None:
            # an invalid manifest is not why: the broker raises a client error, a 400, for one.
            raise APIV1CLIViewError(f"No broker found for manifest kind '{self.manifest_kind}'.")
        response = self.broker.apply(
            request, user=user, account=account, user_profile=user_profile, args=args, kwargs=kwargs
        )
        if response and response.status_code == HTTPStatus.OK:
            logger.debug(
                "Applied %s manifest for %s",
                self.manifest_kind,
                self.manifest_name,
            )
            self.add_confidential_message(response)
        return response

    def add_confidential_message(self, response: SmarterJournaledJsonResponse) -> None:
        """
        Add the broker's confidential message, such as the token of a new API key, to the response.

        The response was journaled when the broker created it, so the journal doesn't contain the message. Never log
        the response afterwards.

        :param response: The response to a successful request, which is changed in place.
        """
        confidential_message = self.broker.confidential_message() if self.broker else None
        if not confidential_message:
            return
        body = json.loads(response.content)
        message = body.get(SmarterJournalApiResponseKeys.MESSAGE, "")
        body[SmarterJournalApiResponseKeys.MESSAGE] = f"{message}. {confidential_message}"
        response.content = json.dumps(body).encode()
        # no browser or proxy may store the response.
        response["Cache-Control"] = "no-store"
