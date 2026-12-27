"""
The name of the manifest kind that describes a budget, ``Budget``, and the limits of what such a manifest may contain.

- ``MANIFEST_KIND`` is what an administrator writes as the ``kind``. It comes from ``SAMKinds``, which defines the names
  of all kinds.
- :data:`DEFAULT_WARNING_THRESHOLD` applies to a budget whose manifest doesn't choose when to warn.
- ``MAX_MESSAGE_LENGTH`` is the maximum length, in characters, of the message that a person reads when the budget
  refuses their request.
- ``MAX_RESOURCES`` is the maximum number of people and resources that one manifest may list, which is enough for a
  large course.

:mod:`smarter.apps.core.identity.manifest.models.budget.spec` enforces the last two, so a manifest that exceeds one of
them is refused when it is loaded.
"""

from smarter_types import SAMKinds

MANIFEST_KIND = SAMKinds.BUDGET.value

DEFAULT_WARNING_THRESHOLD = 80
"""The percentage of a limit at which the ``budget_warning`` signal is sent, unless the manifest chooses another."""
MAX_MESSAGE_LENGTH = 1000
MAX_RESOURCES = 1000
