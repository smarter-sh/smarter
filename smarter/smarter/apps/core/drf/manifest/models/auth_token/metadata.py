"""
The ``metadata`` section of an API key's manifest: the name of the key, and what it is for.

An owner with several API keys has to know later which program has which. The name and description that they write here
are what the web console and ``smarter get`` display. The section has the same fields for this kind as for every other:
see :class:`~smarter.apps.core.manifest.models.AbstractSAMMetadataBase`.
"""

import os
from typing import ClassVar

from smarter.apps.core.manifest.models import AbstractSAMMetadataBase

from .const import MANIFEST_KIND

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"


class SAMSmarterAuthTokenMetadata(AbstractSAMMetadataBase):
    """
    The ``metadata`` of an API key's manifest: its name, and what the key is for.

    A good name says which program has the key, such as ``website_chat`` or ``nightly_backup``, because the token itself
    can't be shown again. Together with the owner's username, the name identifies the key: applying a manifest with a
    name that the owner already uses changes that key, and applying one with a new name creates another.

    **Fields**

    - ``name``: in snake case.
    - ``description``: what the key is for.
    - ``version``: the author's own version of the manifest, e.g. ``1.0.0``.
    - ``tags`` and ``annotations``: for organizing keys, for example by team or client.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER
