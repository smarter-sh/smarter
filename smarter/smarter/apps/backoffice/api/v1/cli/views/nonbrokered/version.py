# pylint: disable=W0613
"""
The cli api's ``version`` command, ``/api/v1/cli/version/``: return the versions of the platform and of the latest cli.

It is what ``smarter version`` calls.
"""

import platform
from http import HTTPStatus
from importlib.metadata import version as package_version

import requests
from celery import __version__ as celery_version
from django import get_version as get_django_version
from Levenshtein import __version__ as levenshtein_version
from openai.version import VERSION as openai_version
from pydantic import VERSION as pydantic_version
from rest_framework import __version__ as rest_framework_version

from smarter.apps.backoffice.api.v1.cli.views.base import (
    APIV1CLIViewError,
    CliBaseApiView,
)
from smarter.apps.backoffice.api.v1.contract.models import (
    CliApiVersion,
    CliApiVersionApi,
    CliApiVersionCli,
)
from smarter.apps.core.infrastructure.services import infrastructure
from smarter.apps.core.journal.enum import (
    SmarterJournalApiResponseKeys,
    SmarterJournalCliCommands,
)
from smarter.apps.core.journal.http import SmarterJournaledJsonResponse
from smarter.common.conf import smarter_settings


class ApiV1CliVersionApiView(CliBaseApiView):
    """
    Return the versions of the platform, of its main Python packages, and of the latest release of the cli.

    The cli's version is downloaded from GitHub for each request, so the request fails if GitHub can't be reached.
    """

    def cli_version(self):
        """
        Return the version of the latest release of the cli, from the ``VERSION`` file of its GitHub repository.

        :returns: The version, e.g. ``0.7.2``.
        :raises APIV1CLIViewError: If GitHub doesn't return the file.
        """
        url = "https://raw.githubusercontent.com/smarter-sh/smarter-cli/main/VERSION"
        response = requests.get(url, timeout=5)

        if response.status_code == 200:
            version = response.text.strip()
            return version
        raise APIV1CLIViewError(f"Failed to get version from {url}. HTTP status code: {response.status_code}")

    def info(self):
        """
        Return the versions of the platform, its main Python packages, and the latest smarter-cli.

        Reads the smarter-cli version from GitHub, a network call.

        :returns: The journaled response, whose data is a :class:`CliApiVersion`.
        :raises APIV1CLIViewError: when the smarter-cli version cannot be read.
        """
        version = CliApiVersion(
            api=CliApiVersionApi(
                version=smarter_settings.version,
                python={
                    "botocore": infrastructure.provider.sdk_version,
                    "celery": celery_version,
                    "django": get_django_version(),
                    "levenshtein": levenshtein_version,
                    "google_genai": package_version("google-genai"),
                    "llamaai": "unknown",
                    "openai": openai_version,
                    "pydantic": pydantic_version,
                    "python": platform.python_version(),
                    "rest_framework": rest_framework_version,
                },
            ),
            cli=CliApiVersionCli(version=self.cli_version()),
        )
        data = {SmarterJournalApiResponseKeys.DATA: version.model_dump(mode="json")}

        return SmarterJournaledJsonResponse(
            request=self.request,
            command=SmarterJournalCliCommands(SmarterJournalCliCommands.VERSION),
            data=data,
            status=HTTPStatus.OK.value,
        )

    def post(self, request):
        """
        Return the versions: see :meth:`info`.

        :param request: The cli's request.
        :returns: The journaled response.
        """
        response = self.info()
        return response
