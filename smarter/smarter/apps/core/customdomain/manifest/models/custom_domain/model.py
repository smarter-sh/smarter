"""
The CustomDomain manifest: the YAML document with which an organization tells Smarter to use its own domain.

Without a custom domain, an application on Smarter has an address on the platform's domain. An organization that wants
its customers to use ``support.example.com`` instead describes ``example.com`` in a manifest, and applies it with
``smarter apply``. This module defines what such a manifest may contain.

**What it provides**

:class:`SAMCustomDomain` is the whole document. The package's other modules define its sections:

- :mod:`~smarter.apps.core.customdomain.manifest.models.custom_domain.metadata`: the name of the resource.
- :mod:`~smarter.apps.core.customdomain.manifest.models.custom_domain.spec`: the domain, and who may see the resource.
  This is the part that the user decides.
- :mod:`~smarter.apps.core.customdomain.manifest.models.custom_domain.status`: how far the registration and
  verification of the domain have come. Smarter writes this part.

**How it works**

The model is used in both directions, by the broker in
:mod:`smarter.apps.core.customdomain.manifest.brokers.custom_domain`:

- ``smarter apply`` sends YAML. The broker validates it with :class:`SAMCustomDomain`, so an invalid domain name is
  refused before anything is saved, and then stores it as a
  :class:`~smarter.apps.core.customdomain.models.CustomDomain` row.
- ``smarter describe`` returns the opposite. The broker builds a :class:`SAMCustomDomain` from the row, with its
  status.

The model's JSON Schema is published, for editors and clients that check a manifest before they send it.
"""

from typing import ClassVar, Optional

from pydantic import Field

from smarter.apps.core.manifest.models import AbstractSAMBase
from smarter.lib.manifest.enum import SAMKeys

from .const import (
    MANIFEST_KIND,
)
from .metadata import SAMCustomDomainMetadata
from .spec import SAMCustomDomainSpec
from .status import SAMCustomDomainStatus

MODULE_IDENTIFIER = MANIFEST_KIND


class SAMCustomDomain(AbstractSAMBase):
    """
    A CustomDomain manifest: an internet domain of an organization's own, on which Smarter serves its applications.

    An LLMClient that is deployed on Smarter has an address on the platform's domain by default. With a custom domain,
    the people who use the application see the organization's own name instead. For example, a company registers
    ``example.com``, and its customers chat with the LLMClient ``support`` at ``support.example.com``. A university
    registers ``ai.example.edu``, and its developers call an LLM provider through the Proxy ``openai`` at
    ``openai.ai.example.edu``.

    The organization already owns the domain, and keeps it at its registrar. The manifest only tells Smarter which
    domain it is. The applications on it are resources of their own: one LLMClient, and any number of Proxies. An
    LLMClient is attached to the domain with the REST API, ``POST /api/v1/llm-clients/<id>/customdomains/<id>``, and a
    Proxy names it in the ``spec.customDomain`` of its own manifest.

    **From manifest to use**

    1. ``smarter apply`` creates or updates the custom domain. Nothing changes in DNS yet.
    2. ``smarter deploy`` registers the domain, which creates its DNS zone.
    3. The organization delegates the domain to Smarter, by adding the NS records in ``status.verificationMessage`` to
       the domain's DNS settings. This also proves that it controls the domain.
    4. Smarter detects the delegation, and ``status.verificationStatus`` becomes ``Verified``. The LLMClient, if it is
       deployed, and the Proxies that use the domain are then served on it.

    ``smarter describe`` returns the manifest with its current ``status`` at every step.

    .. code-block:: yaml

        apiVersion: smarter.sh/v1
        kind: CustomDomain
        metadata:
          name: example_com
          description: The domain of our support assistant.
          version: 1.0.0
        spec:
          config:
            domainName: example.com

    **Fields**

    - ``metadata``: the name and description of the resource.
    - ``spec``: the domain name, and who may see the resource.
    - ``status``: the state of the domain, such as whether it is verified. Smarter sets it, and ``smarter apply``
      ignores it.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    metadata: SAMCustomDomainMetadata = Field(
        ...,
        description=f"{class_identifier}.{SAMKeys.METADATA.value}[obj]: Required, the {MANIFEST_KIND} metadata.",
    )
    spec: SAMCustomDomainSpec = Field(
        ...,
        description=f"{class_identifier}.{SAMKeys.SPEC.value}[obj]: Required, the {MANIFEST_KIND} specification.",
    )
    status: Optional[SAMCustomDomainStatus] = Field(
        default=None,
        description=f"{class_identifier}.{SAMKeys.STATUS.value}[obj]: Optional, Read-only. Stateful status information about the {MANIFEST_KIND}.",
    )
