"""
The Pydantic model of a SqlConnection manifest.

:class:`SAMSqlConnection` validates the whole document, and its ``spec`` is in
:mod:`smarter.apps.backoffice.connection.manifest.models.sql_connection.spec`. The broker,
:class:`~smarter.apps.backoffice.connection.manifest.brokers.sql_connection.SAMSqlConnectionBroker`, converts the model
to and from the Django model.

.. code-block:: yaml

    apiVersion: smarter.sh/v1
    kind: SqlConnection
    metadata:
      name: stackademy_sql
      description: Stackademy's course catalog
      version: 1.0.0
    spec:
      connection:
        dbEngine: django.db.backends.mysql
        authenticationMethod: tcpip
        hostname: mysql.example.com
        port: 3306
        database: stackademy
        username: reader
        password: stackademy_password # the name of a Secret
"""

from typing import ClassVar, Optional

from pydantic import Field

from smarter.apps.backoffice.connection.manifest.models.common.connection.metadata import (
    SAMConnectionCommonMetadata,
)
from smarter.apps.backoffice.connection.manifest.models.common.connection.model import (
    SAMConnectionCommon,
)
from smarter.apps.backoffice.connection.manifest.models.common.connection.status import (
    SAMConnectionCommonStatus,
)

from .const import MANIFEST_KIND
from .spec import SAMSqlConnectionSpec

MODULE_IDENTIFIER = MANIFEST_KIND
"""
The ``class_identifier`` of the manifest's model, ``SqlConnection``.

SAM models use it to name themselves in error messages.
"""


class SAMSqlConnection(SAMConnectionCommon):
    """The manifest of a SqlConnection: how to reach a SQL database that already exists."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    metadata: SAMConnectionCommonMetadata = Field(
        ...,
        description=f"The name, description, version, tags and annotations of the {MANIFEST_KIND}.",
    )
    spec: SAMSqlConnectionSpec = Field(
        ...,
        description=f"The settings of the {MANIFEST_KIND}.",
    )
    status: Optional[SAMConnectionCommonStatus] = Field(
        default=None,
        description=f"What Smarter reports about the {MANIFEST_KIND}. Read only: it is ignored when a manifest is applied.",
    )
