"""
The ``metadata`` of a CustomDomain manifest: the name by which a user and other manifests refer to the domain.

A domain such as ``example.com`` exists on the internet, whatever Smarter calls it. The metadata gives the Smarter
resource that represents it a name, a description, a version, tags and annotations, as for every other kind of
resource:

.. code-block:: yaml

    metadata:
      name: example_com
      description: The domain of our support assistant.
      version: 1.0.0

The owner uses the name in commands such as ``smarter describe customdomain example_com``, and a Proxy's manifest in
its ``spec.customDomain``. The domain itself is ``spec.config.domainName``. The two are separate, so the resource can
be named after its purpose, e.g. ``support_domain``.

:class:`SAMCustomDomainMetadata` adds no field to :class:`~smarter.apps.core.manifest.models.AbstractSAMMetadataBase`,
which defines the fields and validates them.
"""

import os
from typing import ClassVar

from smarter.apps.core.manifest.models import AbstractSAMMetadataBase

from .const import (
    MANIFEST_KIND,
)

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"


class SAMCustomDomainMetadata(AbstractSAMMetadataBase):
    """
    The metadata of a CustomDomain manifest: how people and other manifests refer to the custom domain.

    A custom domain has two names. The domain name, such as ``example.com``, is part of the addresses that visitors
    use, and belongs to ``spec.config.domainName``. The resource name in the metadata, such as ``example_com``, is
    what the owner uses within Smarter: in ``smarter describe``, in the web console's list, and in the
    ``spec.customDomain`` of a Proxy that is served on the domain.

    It is the ``metadata`` section of the manifest that ``smarter apply`` sends, and that ``smarter describe``
    returns.

    **Fields**

    - ``name``: the name of the resource, in snake_case, which is unique among the owner's custom domains.
    - ``description``, ``version``, ``tags`` and ``annotations``: descriptive information, which has no effect on how
      the domain is served.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER
