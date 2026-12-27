"""
The ``status`` of a CustomDomain manifest: how far a domain has come on the way to being usable.

Between ``smarter deploy`` and the first visitor at ``support.example.com``, there is a wait that Smarter doesn't
control. The organization must add NS records at its registrar, and the change can take a day to take effect. The
status tells the organization what Smarter is waiting for.

For example, soon after ``smarter deploy``, ``smarter describe`` returns:

.. code-block:: yaml

    status:
      awsHostedZoneId: Z0123456789ABCDEFGHIJ
      verificationStatus: Verifying
      verificationMessage: >-
        The NS records of example.com are not delegated to Smarter yet. Add these NS records to your root
        domain's DNS settings: ns-123.awsdns-45.com
      verifiedAt: null

Once the domain is delegated and its certificate issuer is ready, ``verificationStatus`` is ``Verified``,
``verifiedAt`` is the time, and the message is empty.

:class:`SAMCustomDomainStatus` defines the fields. The broker's
:meth:`~smarter.apps.core.customdomain.manifest.brokers.custom_domain.SAMCustomDomainBroker.django_orm_to_manifest_dict`
fills them from the database each time that a client describes the domain. The verification task updates the database,
so describing a domain doesn't check DNS, and shows the result of the last check.
"""

import os
from datetime import datetime
from typing import ClassVar, List, Optional

from pydantic import Field

from smarter.apps.core.manifest.models import AbstractSAMStatusBase

from .const import (
    MANIFEST_KIND,
)

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"


class SAMCustomDomainStatus(AbstractSAMStatusBase):
    """
    The current state of a custom domain: whether applications can be served on it, and what is missing if not.

    An organization that registers a domain must wait for a change to DNS, which can take a day to take effect. The
    status answers the questions that arise in the meantime: which NS records to add, whether Smarter has seen them,
    and which applications use the domain.

    ``smarter describe`` returns it as the ``status`` of the manifest. It is read-only: a ``status`` in a manifest
    that a client applies is ignored.

    **Fields**

    - ``verificationStatus``: ``Not Verified`` until ``smarter deploy`` registers the domain, ``Verifying`` while
      Smarter waits for the delegation, then ``Verified`` or ``Failed``. LLMClients and Proxies are served on the
      domain only while it is ``Verified``.
    - ``verificationMessage``: the step that is incomplete, e.g. the NS records that the owner must add to the DNS
      settings of the root domain. It is empty once the domain is verified.
    - ``verifiedAt``: the time of the last successful verification. It is empty unless the domain is verified.
    - ``awsHostedZoneId``: the id of the domain's DNS zone, an AWS Route53 hosted zone. It is empty until ``smarter
      deploy`` registers the domain.
    - ``dnsRecords``: the DNS records that Smarter created in the zone, each as ``<name> <ttl> <type> <value>``.
    - ``dependencies``: the LLMClient and the Proxies that use the domain. The domain cannot be deleted while there
      are any.
    - ``accountNumber`` and ``username``: the account and the user name of the user who requested the description.
    - ``recordLocator``, ``created`` and ``modified``: the identifier of the resource, and the times at which it was
      created and last changed.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    accountNumber: str = Field(
        description=f"{class_identifier}.accountNumber: The account owner of this {MANIFEST_KIND}. Read only.",
    )
    username: str = Field(
        description=f"{class_identifier}.username: The Smarter user who created this {MANIFEST_KIND}. Read only.",
    )
    awsHostedZoneId: Optional[str] = Field(
        default=None,
        description=(
            f"{class_identifier}.awsHostedZoneId: The AWS Route53 hosted zone of this {MANIFEST_KIND}, "
            "once it is registered with smarter deploy. Read only."
        ),
    )
    verificationStatus: str = Field(
        default="Not Verified",
        description=(
            f"{class_identifier}.verificationStatus: Not Verified, Verifying, Verified or Failed. The domain is "
            "Verified when its NS records are delegated to its hosted zone, and its certificate issuer is ready. "
            "Read only."
        ),
    )
    verifiedAt: Optional[datetime] = Field(
        default=None,
        description=f"{class_identifier}.verifiedAt: When the domain was verified. Read only.",
    )
    verificationMessage: Optional[str] = Field(
        default=None,
        description=(
            f"{class_identifier}.verificationMessage: Why the domain is not verified yet, or why its "
            "verification failed. Read only."
        ),
    )
    dnsRecords: List[str] = Field(
        default_factory=list,
        description=f"{class_identifier}.dnsRecords: The DNS records of this {MANIFEST_KIND}. Read only.",
    )
