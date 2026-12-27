"""
The User manifest: the description of a person who uses Smarter, in YAML.

When an organization introduces Smarter, someone has to create a user for every person, put each of them in the right
accounts, and decide who administers what. A manifest records this for one person. A set of them can be reviewed before
anyone gets access, and applied again to a second platform.

:class:`SAMUser` is the manifest as a whole. Its three sections are in the modules beside this one: ``metadata``,
``spec`` and ``status``. :class:`~smarter.apps.core.identity.manifest.brokers.user.SAMUserBroker` builds it, either from
the manifest that a client sends, or from a user in the database.
"""

from typing import ClassVar, Optional

from pydantic import Field

from smarter.apps.core.manifest.models import AbstractSAMBase
from smarter.lib.manifest.enum import SAMKeys

from .const import MANIFEST_KIND
from .metadata import SAMUserMetadata
from .spec import SAMUserSpec
from .status import SAMUserStatus

MODULE_IDENTIFIER = MANIFEST_KIND


class SAMUser(AbstractSAMBase):
    """
    The manifest of a user: a person who can sign in to Smarter, and the accounts to which they belong.

    A person has one user on a platform, however many groups they belong to. An instructor who teaches two class
    sections has one User manifest, which lists the accounts of both sections.

    ``smarter apply`` creates or changes the user that a manifest describes, which only a superuser may do, and
    ``smarter describe`` returns the manifest of an existing user. For example:

    .. code-block:: yaml

        apiVersion: smarter.sh/v1
        kind: User
        metadata:
          name: maria
          username: maria
          description: Teaches Biology 101
          version: 1.0.0
        spec:
          config:
            firstName: Maria
            lastName: Example
            email: maria@example.com
            isActive: true
          accounts:
            - accountNumber: "1234-5678-9012"
              isAccountAdmin: true

    **Fields**

    - ``metadata``: the username, and a description of the person's role.
    - ``spec``: the person's name, email address and permissions, in ``config``, and the accounts to which they belong,
      in ``accounts``.
    - ``status``: what Smarter reports about the user, such as when they joined. It is read-only, and ignored in a
      manifest that is applied.

    A manifest never contains a password. ``spec.config.passwordSecret`` can name a Secret that contains one.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    metadata: SAMUserMetadata = Field(
        ...,
        description=f"{class_identifier}.{SAMKeys.METADATA.value}[obj]: Required, the {MANIFEST_KIND} metadata.",
    )
    spec: SAMUserSpec = Field(
        ...,
        description=f"{class_identifier}.{SAMKeys.SPEC.value}[obj]: Required, the {MANIFEST_KIND} specification.",
    )
    status: Optional[SAMUserStatus] = Field(
        default=None,
        description=f"{class_identifier}.{SAMKeys.STATUS.value}[obj]: Optional, Read-only. Stateful status information about the {MANIFEST_KIND}.",
    )
