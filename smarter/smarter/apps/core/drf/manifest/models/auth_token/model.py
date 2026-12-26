"""
The manifest of an API key: a description of the key in YAML, which can be kept in a Git repository.

An organization that manages its platform with manifests can include its API keys. The manifest records who has a key,
what it is for, whether it is active and from where it may be used, and a change to any of these can be reviewed like a
change to code. It never contains the key's token, which is a secret.

:class:`SAMSmarterAuthToken` is the manifest as a whole. Its three sections are in the modules beside this one:
``metadata``, ``spec`` and ``status``. :mod:`smarter.apps.core.drf.manifest.brokers.auth_token` applies manifests, and
creates one from a key that exists.
"""

from typing import ClassVar, Optional

from pydantic import Field

from smarter.apps.core.manifest.models import AbstractSAMBase
from smarter.lib.manifest.enum import SAMKeys

from .const import MANIFEST_KIND
from .metadata import SAMSmarterAuthTokenMetadata
from .spec import SAMSmarterAuthTokenSpec
from .status import SAMSmarterAuthTokenStatus

MODULE_IDENTIFIER = MANIFEST_KIND


class SAMSmarterAuthToken(AbstractSAMBase):
    """
    The manifest of an API key, with which a program calls Smarter as the user who owns the key.

    ``smarter apply`` creates or changes the key that a manifest describes, and ``smarter describe`` returns the
    manifest of an existing key. For example, the following key works only from the network of a company's web servers:

    .. code-block:: yaml

        apiVersion: smarter.sh/v1
        kind: SmarterAuthToken
        metadata:
          name: website_chat
          description: The chat window of www.example.com
          version: 1.0.0
        spec:
          config:
            username: jdoe
            isActive: true
            allowedNetworks:
              - 203.0.113.0/24

    **The token is not in the manifest**

    The token is the secret that the program sends. Neither ``smarter apply`` nor ``smarter describe`` returns it, and
    Smarter can't show it later. To get a key whose token you can use, issue it in the web console, which displays the
    token once. You can then manage the key with a manifest of the same name.

    **Fields**

    - ``metadata``: the key's name, and what it is for.
    - ``spec``: the key's owner, whether it is active, and from where it may be used.
    - ``status``: when the key was created, changed and last used. It is read-only, and absent from a manifest that is
      applied.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    metadata: SAMSmarterAuthTokenMetadata = Field(
        ...,
        description=f"{class_identifier}.{SAMKeys.METADATA.value}[obj]: Required, the {MANIFEST_KIND} metadata.",
    )
    spec: SAMSmarterAuthTokenSpec = Field(
        ...,
        description=f"{class_identifier}.{SAMKeys.SPEC.value}[obj]: Required, the {MANIFEST_KIND} specification.",
    )
    status: Optional[SAMSmarterAuthTokenStatus] = Field(
        default=None,
        description=f"{class_identifier}.{SAMKeys.STATUS.value}[obj]: Optional, Read-only. Stateful status information about the {MANIFEST_KIND}.",
    )
