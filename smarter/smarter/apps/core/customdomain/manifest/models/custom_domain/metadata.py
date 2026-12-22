"""Smarter API Manifest - CustomDomain.metadata."""

import os
from typing import ClassVar

from smarter.apps.core.customdomain.manifest.models.custom_domain.const import (
    MANIFEST_KIND,
)
from smarter.lib.manifest.models import AbstractSAMMetadataBase

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"


class SAMCustomDomainMetadata(AbstractSAMMetadataBase):
    """Smarter API CustomDomain Manifest - Metadata class."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER
