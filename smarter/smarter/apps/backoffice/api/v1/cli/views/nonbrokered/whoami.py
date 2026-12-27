# pylint: disable=W0613
"""
The cli api's ``whoami`` command, ``/api/v1/cli/whoami/``: return the user and account of an API key.

It is what ``smarter whoami`` calls.
"""

from http import HTTPStatus

from smarter.apps.backoffice.api.v1.contract.models import CliApiWhoami
from smarter.apps.core.account.serializers import AccountSerializer, UserSerializer
from smarter.apps.core.journal.enum import (
    SmarterJournalApiResponseKeys,
    SmarterJournalCliCommands,
)
from smarter.apps.core.journal.http import SmarterJournaledJsonResponse
from smarter.common.conf import smarter_settings

from ..base import APIV1CLIViewNotFoundError, CliBaseApiView


class ApiV1CliWhoamiApiView(CliBaseApiView):
    """
    Return the user and account of the request's API key, and the platform's environment.

    A program can use it to check that a key works.
    """

    @property
    def formatted_class_name(self) -> str:
        """Return the view's class name, as log and error messages show it."""
        inherited_class = super().formatted_class_name
        this_class = f".{ApiV1CliWhoamiApiView.__name__}[{id(self)}]"
        return f"{inherited_class}{self.formatted_text(this_class)}"

    def whoami(self):
        """
        Return the user and account of the request's API key, and the platform's environment, e.g. ``prod``.

        :returns: The journaled response, whose data is a
            :class:`~smarter.apps.backoffice.api.v1.contract.models.CliApiWhoami`.
        :raises APIV1CLIViewNotFoundError: If the user has no user profile, which is answered with a 404.
        """
        if not self.user_profile:
            raise APIV1CLIViewNotFoundError("User profile not found.")
        whoami = CliApiWhoami.model_validate(
            {
                "user": UserSerializer(self.user_profile.user).data,
                "account": AccountSerializer(self.user_profile.account).data,
                "environment": smarter_settings.environment,
            }
        )
        data = {SmarterJournalApiResponseKeys.DATA: whoami.model_dump(mode="json")}
        return SmarterJournaledJsonResponse(
            request=self.request,
            command=SmarterJournalCliCommands(SmarterJournalCliCommands.WHOAMI),
            data=data,
            status=HTTPStatus.OK.value,
        )

    def post(self, request):
        """
        Return the user and account: see :meth:`whoami`.

        :param request: The cli's request.
        :returns: The journaled response.
        """
        response = self.whoami()
        return response
