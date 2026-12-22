"""Smarter API Manifest - FileLibraryPlugin.status."""

import os
from typing import ClassVar, Optional

from pydantic import Field

from smarter.apps.backoffice.llmtool.manifest.models.common.plugin.status import (
    SAMPluginCommonStatus,
)

from .const import MANIFEST_KIND

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"


class SAMFileLibraryPluginStatus(SAMPluginCommonStatus):
    """
    Smarter API Manifest - FileLibraryPlugin.status.

    Adds what the operator's IAM role needs to trust Smarter (ADR-040): the platform's AWS account, and the external id
    that Smarter must present.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    externalId: Optional[str] = Field(
        default=None,
        description=(
            f"{class_identifier}.externalId[str]: the external id that Smarter generated for this {MANIFEST_KIND}. "
            "Your IAM role's trust policy requires it, as the condition sts:ExternalId, so that no other Smarter user "
            "can read your bucket through the role. Read only."
        ),
    )
    platformAccountId: Optional[str] = Field(
        default=None,
        description=(
            f"{class_identifier}.platformAccountId[str]: the AWS account of this Smarter platform, which your IAM "
            "role's trust policy names as the account that may assume it. Read only."
        ),
    )
