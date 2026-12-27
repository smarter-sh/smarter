"""
The Account manifest: the description of a group of users in YAML.

An account stands for a group of people who belong together, such as a company, a department or a class section. A
manifest describes one account, and a set of manifests can describe a whole organization: the university, its
departments and their courses, each of which names the account above it. The set can be kept in a Git repository, and
applied to a new platform to create the same accounts there.

:class:`SAMAccount` is the manifest as a whole. Its three sections are in the modules beside this one: ``metadata``,
``spec`` and ``status``. :class:`~smarter.apps.core.identity.manifest.brokers.account.SAMAccountBroker` builds it,
either from the manifest that a client sends, or from an account in the database.
"""

from typing import ClassVar, Optional

from pydantic import Field

from smarter.apps.core.manifest.models import AbstractSAMBase
from smarter.lib.manifest.enum import SAMKeys

from .const import MANIFEST_KIND
from .metadata import SAMAccountMetadata
from .spec import SAMAccountSpec
from .status import SAMAccountStatus

MODULE_IDENTIFIER = MANIFEST_KIND


class SAMAccount(AbstractSAMBase):
    """
    The manifest of an account: a group of users who belong together, whatever the group is in the real world.

    An account can stand for a company, a department, a class section, a research lab, or a client of a consultancy.
    Users belong to it, own resources in it, and share budgets and reports within it. Accounts form a tree, for example
    with a university above its departments, so a manifest for each of them describes the whole organization.

    ``smarter apply`` creates or changes the account that a manifest describes, and ``smarter describe`` returns the
    manifest of an existing one. Only a superuser may do either. For example:

    .. code-block:: yaml

        apiVersion: smarter.sh/v1
        kind: Account
        metadata:
          name: biology_101
          description: Biology 101, Section 2
          version: 1.0.0
        spec:
          config:
            companyName: Biology 101, Section 2
            parent: "1234-5678-9012"
            hasStudents: true

    **Fields**

    - ``metadata``: the account's name and, optionally, its number.
    - ``spec``: its contact details, its place in the tree, and what it shares.
    - ``status``: what Smarter reports about it, such as when it was created. It is read-only, and ignored in a manifest
      that is applied.

    The users of the account are not in its manifest: each has a User manifest, which lists the accounts to which the
    person belongs. A manifest can't delete an account, because the kind has no ``delete`` command.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    metadata: SAMAccountMetadata = Field(
        ...,
        description=f"{class_identifier}.{SAMKeys.METADATA.value}[obj]: Required, the {MANIFEST_KIND} metadata.",
    )
    spec: SAMAccountSpec = Field(
        ...,
        description=f"{class_identifier}.{SAMKeys.SPEC.value}[obj]: Required, the {MANIFEST_KIND} specification.",
    )
    status: Optional[SAMAccountStatus] = Field(
        default=None,
        description=f"{class_identifier}.{SAMKeys.STATUS.value}[obj]: Optional, Read-only. Stateful status information about the {MANIFEST_KIND}.",
    )
