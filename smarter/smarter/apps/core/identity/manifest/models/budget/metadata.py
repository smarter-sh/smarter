"""
The ``metadata`` section of a Budget manifest: the name of the budget, and what it is for.

A platform can have many budgets, such as an allowance for students and a limit for a client's project, and the name
tells them apart. Unlike most resources, a budget has no owner, so its name must be unique on the whole platform. A name
such as ``biology_101_allowance`` is therefore better than ``allowance``.

The section has the same fields for this kind as for every other: see
:class:`~smarter.apps.core.manifest.models.AbstractSAMMetadataBase`.
"""

import os
from typing import ClassVar

from smarter.apps.core.manifest.models import AbstractSAMMetadataBase

from .const import MANIFEST_KIND

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"


class SAMBudgetMetadata(AbstractSAMMetadataBase):
    """
    The ``metadata`` of a Budget manifest: the budget's name, description, version, tags and annotations.

    A budget has no owner, so its ``name`` is unique on the whole platform, not only within an account. Applying a
    manifest with the name of an existing budget changes that budget. Annotations appear in ``get`` and ``describe``,
    and ``get`` can filter by them.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER
