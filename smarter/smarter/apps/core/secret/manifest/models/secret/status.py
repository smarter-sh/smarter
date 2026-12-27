"""
The ``status`` of a Secret manifest: whose credential it is, and when it was last used.

Credentials accumulate. Somebody who finds a Secret named ``old_crm_key`` wants to know whether anything still depends
on it. ``smarter describe`` answers with this section:

.. code-block:: yaml

    status:
      username: jsmith
      created: 2026-01-15T09:30:00Z
      modified: 2026-03-02T14:05:00Z
      last_accessed: 2026-03-02T14:06:11Z
      dependencies: []

``last_accessed`` says when the value was last read, and ``dependencies`` lists the resources that refer to the
Secret. Smarter writes the section, and ignores it in a manifest that a client applies.

:class:`SAMSecretStatus` adds the owner and the time of the last use to the fields of
:class:`~smarter.apps.core.manifest.models.AbstractSAMStatusBase`.
"""

import os
from datetime import datetime
from typing import ClassVar, Optional

from pydantic import Field

from smarter.apps.core.manifest.models import AbstractSAMStatusBase

from .const import MANIFEST_KIND

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"


class SAMSecretStatus(AbstractSAMStatusBase):
    """
    What Smarter reports about a stored credential: its owner, its history, and what depends on it.

    ``smarter describe`` returns it as the ``status`` of the manifest. It helps to decide whether a credential is
    still needed, and whether it can be deleted. It is read-only: a ``status`` in a manifest that a client applies is
    ignored.

    **Fields**

    - ``accountNumber`` and ``username``: the account and the user name of the Secret's owner.
    - ``last_accessed``: when the value was last read, or null if it never was. Describing the Secret reads the value,
      and therefore changes the time. Some of the platform's own reads aren't recorded.
    - ``created`` and ``modified``: when the Secret was created, and when it was last saved.
    - ``dependencies``: the resources that use the Secret, such as a Provider or a SqlConnection. The Secret can't be
      deleted with ``smarter delete`` while there are any.
    - ``recordLocator``: the Secret's identifier across Smarter's reports and logs.
    """

    # pylint: disable=missing-class-docstring
    class Config:
        frozen = True  # Make all fields read-only after creation, like Kubernetes status

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    accountNumber: str = Field(
        description=f"{class_identifier}.account_number: The account owner of this {MANIFEST_KIND}. Read only.",
    )

    username: str = Field(
        description=f"{class_identifier}.account_number: The Smarter user who created this {MANIFEST_KIND}. Read only.",
    )

    last_accessed: Optional[datetime] = Field(
        None,
        description=f"{class_identifier}.last_accessed: The date in which this {MANIFEST_KIND} was most recently accessed. Read only.",
    )
