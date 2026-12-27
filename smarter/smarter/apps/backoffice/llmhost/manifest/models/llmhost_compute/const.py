"""
Provides the defaults and the limits of the LLMHostCompute manifest's fields.

The manifest's model, :mod:`smarter.apps.backoffice.llmhost.manifest.models.llmhost_compute.spec`, enforces them when a
manifest is applied.
"""

from smarter_types import SAMKinds

MANIFEST_KIND = SAMKinds.LLM_HOST_COMPUTE.value
"""The ``kind`` of the manifest: LLMHostCompute."""

DEFAULT_DISK_SIZE_GB = 100
"""The default size of a node's disk, in GiB."""

DEFAULT_MAX_NODES = 4
"""The default of the most nodes that Smarter adds to a node group."""

MAX_NODES = 100
"""The highest ``nodeGroup.maxNodes`` that a manifest can set."""

DEFAULT_CURRENCY = "USD"
"""The default currency of a node's price."""
