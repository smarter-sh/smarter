"""The read-only ``status`` section of a Proxy manifest: its owner, its url, and where it forwards requests to."""

import os
from typing import ClassVar, Optional

from pydantic import Field

from smarter.apps.core.manifest.models import AbstractSAMStatusBase

from .const import MANIFEST_KIND

filename = os.path.splitext(os.path.basename(__file__))[0]
"""The module's name, without its extension."""

MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"
"""The name of this section in the models' error messages."""


class SAMProxyStatus(AbstractSAMStatusBase):
    """
    The owner and URL of a Proxy, and the address to which it forwards requests.

    Read only. Besides ownership, it reports where the Proxy is, and where it forwards to.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    accountNumber: str = Field(
        description=f"The account number of the {MANIFEST_KIND}'s owner. Read only.",
    )
    username: str = Field(
        description=f"The username of the {MANIFEST_KIND}'s owner. Read only.",
    )
    url: Optional[str] = Field(
        default=None,
        description=(
            f"The URL of the {MANIFEST_KIND}'s passthrough endpoint, to use as the base "
            "URL of the provider's SDK: https://<name>.<domain>/ once spec.customDomain is verified, else "
            "/api/v1/proxy/<name>/ on the platform. Read only."
        ),
    )
    upstreamUrl: Optional[str] = Field(
        default=None,
        description=(
            "The base URL of the provider's API, to which requests are "
            "forwarded: spec.baseUrl, else the Provider's. Read only."
        ),
    )
    apiKeySecret: Optional[str] = Field(
        default=None,
        description=(
            "The name of the Secret whose API key is added to requests: "
            "spec.apiKey, else the Provider's. None if there is none. Read only."
        ),
    )
