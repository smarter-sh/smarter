"""
The Pydantic model of an ApiConnection manifest.

:class:`SAMApiConnection` validates the whole document, and its ``spec`` is in
:mod:`smarter.apps.backoffice.connection.manifest.models.api_connection.spec`. The broker,
:class:`~smarter.apps.backoffice.connection.manifest.brokers.api_connection.SAMApiConnectionBroker`, converts the model
to and from the Django model.

.. code-block:: yaml

    apiVersion: smarter.sh/v1
    kind: ApiConnection
    metadata:
      name: weather_api
      description: The city's weather service
      version: 1.0.0
    spec:
      connection:
        baseUrl: https://api.example.com
        apiKey: weather_api_key # the name of a Secret
        authMethod: token
"""

from typing import ClassVar

from pydantic import Field

from smarter.apps.backoffice.connection.manifest.models.common.connection.model import (
    SAMConnectionCommon,
)

from .const import MANIFEST_KIND
from .spec import SAMApiConnectionSpec

MODULE_IDENTIFIER = MANIFEST_KIND
"""
The ``class_identifier`` of the manifest's model, ``ApiConnection``.

SAM models use it to name themselves in error messages.
"""


class SAMApiConnection(SAMConnectionCommon):
    """The manifest of an ApiConnection: how to reach a web API, with which credential, and through which proxy."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    spec: SAMApiConnectionSpec = Field(
        ...,
        description=f"The settings of the {MANIFEST_KIND}.",
    )
