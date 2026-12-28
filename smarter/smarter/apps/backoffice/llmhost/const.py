"""
Provides the llmhost app's constants: its Kubernetes names and labels, container images, and the timing of its checks.

The limits and defaults of the manifests are in the ``const`` modules beside the manifests' models.
"""

import os

from django.utils.translation import gettext_noop

namespace = "llmhost"
"""The namespace of the app's urls."""

presentation_app_name = gettext_noop("LLMHost")
"""The app's name for people.

It is marked for translation, and translated where it is shown.
"""

HERE = os.path.abspath(os.path.dirname(__file__))
"""The absolute path of the app's folder."""

# --- Kubernetes ---------------------------------------------------------------

RESOURCE_PREFIX = "llmhost"
"""The prefix of the names of an LLMHost's Kubernetes resources: llmhost-<id>-<name>."""
MAX_RESOURCE_NAME_LENGTH = 50
"""Leaves room for the suffixes that Kubernetes adds to pod names, within 63 characters."""
LABEL_LLMHOST = "smarter.sh/llmhost"
"""The label of an LLMHost's resources, by which they are observed and destroyed.

Its value is their base name.
"""

LABEL_ACCOUNT = "smarter.sh/account-number"
"""The label with the account number of the LLMHost's owner."""

LABEL_COMPUTE = "smarter.sh/compute"
"""The node label of an LLMHostCompute's node group, and its LLMHosts' pod label and node selector."""
TAINT_COMPUTE = LABEL_COMPUTE
"""The taint of a CPU node group's nodes, so that only LLMHosts are scheduled on them."""
TAINT_GPU = "nvidia.com/gpu"
"""
The taint of a GPU node group's nodes.

The NVIDIA device plugin, which a GPU node needs to
advertise its GPUs, tolerates it, and pods that do not request GPUs do not.
"""
MODELS_MOUNT_PATH = "/models"
"""Where the model volume is mounted.

Engines cache downloaded weights here.
"""
# a memory-backed emptyDir volume's mount path, not a temp file.
SHM_MOUNT_PATH = "/dev/shm"  # nosec B108
"""Where the shared-memory volume, a memory-backed emptyDir, is mounted.

PyTorch-based engines exchange tensors between processes through /dev/shm, and a container's
default 64 MB is too small.
"""
# the server must listen on the pod's interfaces, so that its Service can reach it.
CONTAINER_BIND_ADDRESS = "0.0.0.0"  # nosec B104
"""The address that inference servers listen on, inside their container.

Every interface of the pod, so that its Service can reach it. What can reach the pod is decided
by the Service, which is inside the cluster, and the optional Ingress, not by this address.
"""
SERVICE_PORT = 80
"""The port of an LLMHost's Service, inside the cluster."""

MANAGED_KINDS = ["deployment", "service", "ingress", "secret"]
"""The kinds of an LLMHost's Kubernetes resources that undeploy deletes.

The model volume is kept, unless purged.
"""
VOLUME_KIND = "persistentvolumeclaim"
"""The kind of the model volume."""

DEFAULT_CPU = "2"
"""The CPU that a pod requests, if its manifest doesn't say."""

DEFAULT_MEMORY = "8Gi"
"""The memory that a pod requests, if its manifest doesn't say."""

DEFAULT_IMAGES = {
    "vllm": "vllm/vllm-openai:latest",
    "tgi": "ghcr.io/huggingface/text-generation-inference:latest",
    "sglang": "lmsysorg/sglang:latest",
    "llama_cpp": "ghcr.io/ggml-org/llama.cpp:server-cuda",
    "ollama": "ollama/ollama:latest",
    "tei": "ghcr.io/huggingface/text-embeddings-inference:latest",
}
"""
The official image of each engine.

They float with their projects' releases. Pin a version, with ``spec.engine.image``, for reproducible production
deployments.
"""

DEFAULT_CPU_IMAGES = {
    "llama_cpp": "ghcr.io/ggml-org/llama.cpp:server",
    "tei": "ghcr.io/huggingface/text-embeddings-inference:cpu-latest",
}
"""The images of engines that have a separate build for CPU-only nodes."""
S3_DOWNLOAD_IMAGE = "amazon/aws-cli:latest"
"""The image of the init container that copies weights from S3."""

URL_DOWNLOAD_IMAGE = "curlimages/curl:latest"
"""The image of the init container that downloads a weights file."""

# --- Secrets ------------------------------------------------------------------

API_KEY_SECRET_NAME = "llmhost_{name}_api_key"
"""The name of the Smarter Secret in which Smarter stores a generated API key."""
API_KEY_BYTES = 32
"""The number of random bytes of a generated API key."""

# --- Observability ------------------------------------------------------------

HEALTH_CHECK_TIMEOUT_SECONDS = 5
"""How long a health check waits for the inference server."""

DEFAULT_LOG_LINES = 200
"""How many log lines are returned, unless the request says."""

MAX_LOG_LINES = 5000
"""The most log lines that a request can get."""

STATUS_REFRESH_MINUTES = 5
"""How often Celery Beat refreshes the status of deployed LLMHosts, and reconciles every compute."""

# --- Compute ------------------------------------------------------------------

RECONCILE_INTERVAL_SECONDS = 30
"""How often a compute is reconciled while its node group is adding or removing nodes."""
RECONCILE_MAX_ATTEMPTS = 60
"""How many times a compute is reconciled before Celery Beat's reconcile takes over: 30 minutes."""
TASK_NAME_PREFIX = "smarter.apps.llmhost.tasks"
"""
The prefix of every llmhost task's Celery name, e.g. ``smarter.apps.llmhost.tasks.launch_llmhost``.

The tasks are defined in the modules of :mod:`smarter.apps.backoffice.llmhost.tasks`, and each names itself with this
prefix, rather than by its module, so that its name stays the one that Celery Beat's schedule
(``smarter.workers.celerybeat``) and any message already waiting in Redis use.
"""
