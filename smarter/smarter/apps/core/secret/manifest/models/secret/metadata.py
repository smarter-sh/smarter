"""Smarter API Manifest - Secret.metadata."""

import os
from typing import ClassVar

from pydantic import Field

from smarter.apps.core.manifest.models import AbstractSAMMetadataBase

# Secret Manifest
from .const import MANIFEST_KIND

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"


class SAMSecretMetadata(AbstractSAMMetadataBase):
    """Smarter API Secret Manifest - Metadata class."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    name: str = Field(
        ...,
        description=(
            f"{class_identifier}.name[str]. Required. The name of the secret. camelCase, no spaces, no special characters."
        ),
    )
