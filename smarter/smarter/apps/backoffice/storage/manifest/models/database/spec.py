"""
Smarter API Manifest - Database.spec.

The spec defines the size limit and the lifecycle of an app's database, for example:

.. code-block:: yaml

    spec:
      config:
        limitMb: 500
        lifecycle:
          deleteAfterDaysUnused: 180
"""

import os
from typing import ClassVar, Optional

from pydantic import BaseModel, ConfigDict, Field

from smarter.apps.backoffice.storage.manifest.models.common import SAMStorageLifecycle
from smarter.apps.core.manifest.models import AbstractSAMOwnedSpecBase

from .const import MANIFEST_KIND

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"


class SAMDatabaseSpecConfig(BaseModel):
    """The configuration of a Database: its size limit and its lifecycle."""

    model_config = ConfigDict(extra="forbid")

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".config"

    limitMb: Optional[int] = Field(
        default=None,
        ge=1,
        description=(
            f"{class_identifier}.limitMb: how many megabytes it may hold. Optional. The platform sets the default and "
            "the largest limit. Example: 500."
        ),
    )
    lifecycle: SAMStorageLifecycle = Field(
        ..., description=f"{class_identifier}.lifecycle[obj]: Required, when its data is deleted."
    )


class SAMDatabaseSpec(AbstractSAMOwnedSpecBase):
    """Smarter API Database Manifest - Spec class."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    config: SAMDatabaseSpecConfig = Field(
        ...,
        description=f"{class_identifier}.config[obj]: Required, the limit and the lifecycle of the {MANIFEST_KIND}.",
    )
