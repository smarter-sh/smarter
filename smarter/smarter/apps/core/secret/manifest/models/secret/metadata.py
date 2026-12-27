"""
The ``metadata`` of a Secret manifest: the name by which other manifests refer to the credential.

A SqlConnection needs a password, but its manifest must not contain one. It contains the name of a Secret, such as
``sales_db_password``, and this section of the Secret's manifest is where that name is given:

.. code-block:: yaml

    metadata:
      name: sales_db_password
      description: The read-only user of the sales database.
      version: 1.0.0

:class:`SAMSecretMetadata` has the fields of :class:`~smarter.apps.core.manifest.models.AbstractSAMMetadataBase`, as
every kind does. Write nothing confidential in them, because the metadata is displayed in lists and logs. The
credential belongs in the ``spec``.
"""

import os
from typing import ClassVar

from pydantic import Field

from smarter.apps.core.manifest.models import AbstractSAMMetadataBase

# Secret Manifest
from .const import MANIFEST_KIND

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"


class SAMSecretMetadata(AbstractSAMMetadataBase):
    """
    The metadata of a Secret manifest: the name and the description of a stored credential.

    The name is what makes a Secret usable. A Provider, a Connection or a Proxy that needs the credential contains the
    name in its own manifest, and Smarter finds the value when it is needed. Choose a name that says what the
    credential is for, such as ``openai_api_key`` or ``sales_db_password``.

    None of these fields is encrypted, and lists, API responses and logs contain them. Don't write any part of the
    credential in them.

    **Fields**

    - ``name``: the name of the Secret, in snake_case, which is unique among the owner's Secrets. Applying a manifest
      with another name creates another Secret.
    - ``description``, ``version``, ``tags`` and ``annotations``: information for people and integrations, which has
      no effect on how the credential is used.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    name: str = Field(
        ...,
        description=(
            f"{class_identifier}.name[str]. Required. The name of the secret. snake_case, no spaces, no special characters."
        ),
    )
