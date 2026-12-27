"""
The Secret manifest: the YAML document with which a user gives Smarter a credential to keep.

Before an LLMClient can query a company's database, or call an LLM provider in the company's name, Smarter needs the
password or the API key. A user can provide it by applying a Secret manifest. This module defines what the manifest
may contain.

**What it provides**

:class:`SAMSecret` is the whole document. The package's other modules define its sections:

- :mod:`~smarter.apps.core.secret.manifest.models.secret.metadata`: the name of the Secret.
- :mod:`~smarter.apps.core.secret.manifest.models.secret.spec`: the credential, and when it expires.
- :mod:`~smarter.apps.core.secret.manifest.models.secret.status`: when Smarter created the Secret, and last used it.

**How it works**

:class:`~smarter.apps.core.secret.manifest.brokers.secret.SAMSecretBroker` uses the model in both directions.
``smarter apply`` validates the client's YAML with it, and then encrypts and stores the value. ``smarter describe``
builds the model from the stored Secret, and returns it with a masked value.

The model's JSON Schema is published, for editors and clients that check a manifest before they send it.
"""

from typing import ClassVar, Optional

from pydantic import Field

from smarter.apps.core.manifest.models import AbstractSAMBase
from smarter.lib.manifest.enum import SAMKeys

from .const import MANIFEST_KIND
from .metadata import SAMSecretMetadata
from .spec import SAMSecretSpec
from .status import SAMSecretStatus

MODULE_IDENTIFIER = MANIFEST_KIND


class SAMSecret(AbstractSAMBase):
    """
    A Secret manifest: a password, an API key or another credential that Smarter is to keep.

    AI applications use other systems, and those systems ask who is calling. A Secret is the answer to that question,
    kept in one safe place. It might be the API key of an organization's account with OpenAI, the password of its
    sales database, or the access token of its CRM system.

    Other manifests refer to the Secret by its name and never contain the value, so they can be shared, and kept in a
    Git repository. When the credential changes, only the Secret is updated, and every resource that refers to it uses
    the new value.

    .. code-block:: yaml

        apiVersion: smarter.sh/v1
        kind: Secret
        metadata:
          name: sales_db_password
          description: The read-only user of the sales database.
          version: 1.0.0
        spec:
          config:
            value: <the password>
            expiration_date: 2030-12-31

    **Keep this manifest private**

    It is the one manifest that contains the credential in plain text. Smarter encrypts the value before it stores it,
    but can't protect the file. Don't commit the file to a repository. Delete it, or remove the value, after ``smarter
    apply``.

    **Fields**

    - ``metadata``: the name and the description of the Secret.
    - ``spec``: the credential, when it expires, and whether the administrators of the account may manage it.

    ``smarter describe`` returns the manifest with a status section, which says when the Secret was created, changed and
    last read. ``smarter apply`` ignores that section.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    metadata: SAMSecretMetadata = Field(
        ...,
        description=f"{class_identifier}.{SAMKeys.METADATA.value}[obj]: Required, the {MANIFEST_KIND} metadata.",
    )
    spec: SAMSecretSpec = Field(
        ...,
        description=f"{class_identifier}.{SAMKeys.SPEC.value}[obj]: Required, the {MANIFEST_KIND} specification.",
    )
    status: Optional[SAMSecretStatus] = Field(
        default=None,
        description=f"{class_identifier}.{SAMKeys.STATUS.value}[obj]: Optional, Read-only. Stateful status information about the {MANIFEST_KIND}.",
    )
