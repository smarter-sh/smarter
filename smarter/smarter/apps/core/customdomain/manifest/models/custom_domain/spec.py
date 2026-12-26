"""
The ``spec`` of a CustomDomain manifest: the domain on which Smarter serves an organization's applications.

A custom domain gives an organization's applications addresses under its own name, instead of the platform's domain.
The manifest names the domain:

.. code-block:: yaml

    spec:
      config:
        domainName: llmclients.example.com

``smarter deploy`` then registers the domain, by creating its DNS zone, e.g. an AWS Route53 hosted zone. The domain is
verified once the zone's NS records are added to the DNS settings of the root domain, and its certificate issuer is
ready. An LLMClient is attached to the domain with the REST API, ``POST /api/v1/llm-clients/<id>/customdomains/<id>``,
and a Proxy names it in the ``spec.customDomain`` of its own manifest. Each is then served at a host of its own, which
is its name followed by the domain, e.g. ``support.llmclients.example.com``.

:class:`SAMCustomDomainSpecConfig` normalizes and validates the domain name, so an invalid one is rejected when the
manifest is applied.
"""

import os
from typing import ClassVar

from pydantic import Field, field_validator

from smarter.apps.core.manifest.models import (
    AbstractSAMOwnedSpecBase,
    AbstractSAMSpecBase,
)
from smarter.lib.django.validators import SmarterValidator
from smarter.lib.manifest.exceptions import SAMValidationError

from .const import (
    MANIFEST_KIND,
)

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"


class SAMCustomDomainSpecConfig(AbstractSAMSpecBase):
    """
    The configuration of a custom domain: the domain that the organization delegates to Smarter.

    It can be a root domain, or a subdomain that is set aside for Smarter. If the organization delegates a subdomain,
    such as ``ai.example.edu``, its website and email on ``example.edu`` are not affected. If it delegates the root
    domain, Smarter's zone answers for all of the domain's DNS, including the records of any website and email that
    already use it.

    It is the ``spec.config`` section of a CustomDomain manifest.

    **Fields**

    - ``domainName``: the domain, e.g. ``llmclients.example.com``. It is converted to lower case, and a trailing dot
      is removed. It must be a valid host name. Once ``smarter deploy`` has registered the domain, it cannot be
      changed: create another CustomDomain instead.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".config"

    domainName: str = Field(
        ...,
        description=(
            f"{class_identifier}.domainName[str]. Required. The domain name, e.g. 'llmclients.example.com'. "
            "It cannot be changed once the domain has been registered."
        ),
    )

    @field_validator("domainName")
    @classmethod
    def validate_domain_name(cls, v: str) -> str:
        """
        Normalize and validate the domain name.

        Surrounding whitespace and a trailing dot are removed, and the name is converted to lower case.

        :param v: The domain name from the manifest.
        :returns: The normalized domain name.
        :raises SAMValidationError: If the domain name is not valid.
        """
        v = v.strip().lower().rstrip(".")
        try:
            SmarterValidator.validate_domain(v)
        except Exception as e:
            raise SAMValidationError(f"{cls.class_identifier}.domainName '{v}' is not a valid domain name.") from e
        return v


class SAMCustomDomainSpec(AbstractSAMOwnedSpecBase):
    """
    The specification of a custom domain: which domain it is, and who in the account may see it.

    It is the part of a CustomDomain manifest that the owner writes, whereas Smarter writes the ``status``. The
    specification doesn't list the applications on the domain. Each LLMClient or Proxy refers to the custom domain,
    and ``status.dependencies`` lists the ones that do.

    **Fields**

    - ``config``: the domain name.
    - ``sharing``: ``private``, the default, or ``shared``. Only the owner sees a private custom domain. The members
      of the owner's account also see a shared one, and can use it for their own Proxies, for example when an
      administrator registers one domain for a whole department.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    config: SAMCustomDomainSpecConfig = Field(
        ...,
        description=f"{class_identifier}.config[object]. Required. The configuration of the {MANIFEST_KIND}.",
    )
