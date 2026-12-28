"""
Provides the defaults, the limits and the patterns of the LLMHost manifest's fields.

The manifest's model, :mod:`smarter.apps.backoffice.llmhost.manifest.models.llmhost.spec`, enforces them when a manifest
is applied.
"""

from smarter_types import SAMKinds

MANIFEST_KIND = SAMKinds.LLM_HOST.value
"""The ``kind`` of the manifest: LLMHost."""

DEFAULT_REPLICAS = 1
"""The default number of replicas."""

DEFAULT_STORAGE_SIZE = "50Gi"
"""Default size of the model volume, which caches the weights across restarts."""
DEFAULT_SHM_SIZE = "8Gi"
"""Default size of /dev/shm, which PyTorch-based engines use for inter-process communication."""
DEFAULT_STARTUP_TIMEOUT_SECONDS = 3600
"""Default time that the inference server has to download and load the weights before it is restarted."""
DEFAULT_PERIOD_SECONDS = 10
"""The default time between two health checks of a replica."""

DEFAULT_GPU_RESOURCE = "nvidia.com/gpu"
"""The name by which Kubernetes counts a node's NVIDIA GPUs."""

MAX_REPLICAS = 16
"""The most replicas that an LLMHost can have."""

MAX_GPU_COUNT = 16
"""The most GPUs that a replica can request."""

MAX_ARGS = 100
"""The most items of ``engine.args``."""

K8S_QUANTITY_PATTERN = r"^[0-9]+(\.[0-9]+)?(m|k|Ki|M|Mi|G|Gi|T|Ti|P|Pi|E|Ei)?$"
"""A Kubernetes resource quantity, e.g. ``500m``, ``4`` or ``24Gi``."""
K8S_LABEL_VALUE_PATTERN = r"^(([A-Za-z0-9][-A-Za-z0-9_.]*)?[A-Za-z0-9])?$"
"""The value of a Kubernetes label."""

ENV_NAME_PATTERN = r"^[A-Za-z_][A-Za-z0-9_]*$"
"""The name of an environment variable."""

HOSTNAME_PATTERN = r"^(?=.{1,253}$)([a-z0-9]([-a-z0-9]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$"
"""A fully qualified hostname, in lower case, e.g. ``llm.example.com``."""
