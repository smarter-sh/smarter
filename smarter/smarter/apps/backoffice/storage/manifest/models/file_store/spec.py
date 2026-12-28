"""
The ``spec`` section of a FileStore manifest.

The spec defines the size limit and the lifecycle of an app's file storage, for example:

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
"""The name of this section in the models' error messages."""


class SAMFileStoreSpecConfig(BaseModel):
    """The configuration of a FileStore: its size limit and its lifecycle."""

    model_config = ConfigDict(extra="forbid")

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".config"

    limitMb: Optional[int] = Field(
        default=None,
        ge=1,
        description=(
            "How many megabytes it may hold. Optional. The platform sets the default and "
            "the largest limit. Example: 500."
        ),
    )
    lifecycle: SAMStorageLifecycle = Field(..., description="When Smarter deletes the files.")


class SAMFileStoreSpec(AbstractSAMOwnedSpecBase):
    """The ``spec`` of a FileStore manifest, whose ``config`` sets the size limit and the lifecycle."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    config: SAMFileStoreSpecConfig = Field(
        ...,
        description="The size limit and the lifecycle of the FileStore.",
    )
