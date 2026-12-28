"""
The ``metadata`` of a Provider manifest: its name, description, version, tags and annotations.

:class:`SAMProviderMetadata` adds nothing to the metadata that every SAM kind shares
(:class:`~smarter.apps.core.manifest.models.AbstractSAMMetadataBase`). The manifest's ``metadata.name`` is the
Provider's name, which LLMClients and Guardrails refer to it by, e.g. ``openai``.
"""

import os
from typing import ClassVar

from smarter.apps.core.manifest.models import AbstractSAMMetadataBase

from .const import MANIFEST_KIND

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"
"""The name of this module's models in their errors: ``Provider.metadata``."""


class SAMProviderMetadata(AbstractSAMMetadataBase):
    """The ``metadata`` of a Provider.

    LLMClients and Proxies name the provider in their ``provider`` field.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER
