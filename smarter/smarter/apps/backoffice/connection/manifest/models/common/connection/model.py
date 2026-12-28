"""
The Pydantic model that the manifests of both kinds of connection extend.

:class:`SAMConnectionCommon` defines the ``metadata`` and ``status`` sections.
:class:`~smarter.apps.backoffice.connection.manifest.models.api_connection.model.SAMApiConnection` and
:class:`~smarter.apps.backoffice.connection.manifest.models.sql_connection.model.SAMSqlConnection` add their own
``spec``.
"""

from typing import ClassVar, Optional

from pydantic import Field

from smarter.apps.core.manifest.models import AbstractSAMBase

from .const import MANIFEST_KIND
from .metadata import (
    SAMConnectionCommonMetadata,
)
from .status import (
    SAMConnectionCommonStatus,
)

MODULE_IDENTIFIER = MANIFEST_KIND
"""
The ``class_identifier`` of the shared model, ``Connection``.

SAM models use it to name themselves in error messages.
"""


class SAMConnectionCommon(AbstractSAMBase):
    """The fields that the ApiConnection and SqlConnection manifests have in common."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    metadata: SAMConnectionCommonMetadata = Field(
        ...,
        description=f"The name, description, version, tags and annotations of the {MANIFEST_KIND}.",
    )

    status: Optional[SAMConnectionCommonStatus] = Field(
        default=None,
        description=f"What Smarter reports about the {MANIFEST_KIND}. Read only: it is ignored when a manifest is applied.",
    )
