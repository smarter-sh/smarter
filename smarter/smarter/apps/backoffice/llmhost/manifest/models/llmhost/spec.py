"""
The ``spec`` section of an LLMHost manifest.

An LLMHost is a large language model that Smarter hosts on Kubernetes. Applying the
manifest stores it; ``smarter deploy`` launches it, creating a Deployment, Service,
PersistentVolumeClaim, and optionally an Ingress and a Secret, in the environment's
namespace; ``smarter undeploy`` destroys them.

The spec separates *what* is served (``model``) from *how* it is served (``engine``),
and from *where* it runs (``compute``, ``resources``, ``storage``, ``network``), so that a
model from any source can be served by any engine that supports that source.

``compute`` names an LLMHostCompute: a kind of node, e.g. g6.2xlarge with one NVIDIA L4, and the
node group of those nodes, which Smarter scales as LLMHosts are launched and destroyed.
``resources`` is what one replica's pod requests of that node; it must fit the node.

.. code-block:: yaml

    spec:
      model:
        source: huggingface                     # huggingface, ollama, s3, url or pvc
        repository: meta-llama/Llama-3.1-8B-Instruct
        revision: main
        servedName: llama-3.1-8b-instruct       # the model name of the OpenAI API
        tokenSecret: huggingface_token          # a Smarter Secret, for gated models
        task: text-generation                   # text-generation or embedding
        parameterCount: 8030000000
        contextWindow: 131072
        quantization: bf16
        capabilities:
          functionCalling: true
      engine:
        name: vllm                              # vllm, tgi, sglang, llama_cpp, ollama, tei or custom
        contextLength: 16384
        args:
          - --enable-auto-tool-choice
          - --tool-call-parser=llama3_json
      compute: gpu_a10g_1x                      # an LLMHostCompute: the node, and its node group
      resources:                                # what one replica's pod requests of the node
        gpuCount: 1
        cpu: "4"
        memory: 24Gi
      storage:
        size: 50Gi
      network:
        ingress: true
"""

import os
import re
from typing import ClassVar, Literal, Optional

from pydantic import ConfigDict, Field, field_validator, model_validator

from smarter.apps.backoffice.llmhost.manifest.enum import (
    SAMLLMHostApiFormat,
    SAMLLMHostEngine,
    SAMLLMHostModelSource,
    SAMLLMHostQuantization,
    SAMLLMHostStorageAccessMode,
    SAMLLMHostTask,
)
from smarter.apps.core.manifest.models import (
    AbstractSAMOwnedSpecBase,
    AbstractSAMSpecBase,
)
from smarter.lib.manifest.exceptions import SAMValidationError
from smarter.lib.typing import SmarterDictType

from .const import (
    DEFAULT_GPU_RESOURCE,
    DEFAULT_PERIOD_SECONDS,
    DEFAULT_REPLICAS,
    DEFAULT_SHM_SIZE,
    DEFAULT_STARTUP_TIMEOUT_SECONDS,
    DEFAULT_STORAGE_SIZE,
    ENV_NAME_PATTERN,
    HOSTNAME_PATTERN,
    K8S_QUANTITY_PATTERN,
    MANIFEST_KIND,
    MAX_ARGS,
    MAX_GPU_COUNT,
    MAX_REPLICAS,
)

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"
"""The name of the section in error messages: ``LLMHost.spec``."""

ALL_SOURCES = frozenset(SAMLLMHostModelSource.all())
"""Every model source."""

HF_AND_LOCAL = frozenset(
    [SAMLLMHostModelSource.HUGGINGFACE.value, *SAMLLMHostModelSource.local()],
)
"""The Hugging Face Hub, and the sources that are loaded from the model volume: every source but ``ollama``."""

ENGINE_RULES: dict[str, SmarterDictType] = {
    # sources: the model sources that the engine can load.
    # tasks: the tasks that the engine can serve.
    # apiKey: whether the engine authenticates requests with an API key.
    # requiresFile: whether the engine loads a single weights file, e.g. GGUF, rather than a directory.
    # requiresGpu: whether the engine's default image requires a GPU.
    SAMLLMHostEngine.VLLM.value: {"sources": HF_AND_LOCAL, "tasks": None, "apiKey": True, "requiresGpu": True},
    SAMLLMHostEngine.TGI.value: {"sources": HF_AND_LOCAL, "tasks": {"text-generation"}, "apiKey": False},
    SAMLLMHostEngine.SGLANG.value: {"sources": HF_AND_LOCAL, "tasks": None, "apiKey": True, "requiresGpu": True},
    SAMLLMHostEngine.LLAMA_CPP.value: {
        "sources": HF_AND_LOCAL,
        "tasks": None,
        "apiKey": True,
        "requiresFile": True,
    },
    SAMLLMHostEngine.OLLAMA.value: {
        "sources": frozenset([SAMLLMHostModelSource.OLLAMA.value, SAMLLMHostModelSource.HUGGINGFACE.value]),
        "tasks": None,
        "apiKey": False,
    },
    SAMLLMHostEngine.TEI.value: {"sources": HF_AND_LOCAL, "tasks": {"embedding"}, "apiKey": True},
    SAMLLMHostEngine.CUSTOM.value: {"sources": ALL_SOURCES, "tasks": None, "apiKey": False},
}
"""What each engine supports, for validation.

``tasks: None`` means any task.
"""


def engine_supports_task(engine: str, task: str) -> bool:
    """
    Return whether an engine can serve a task.

    :param engine: A :class:`~smarter.apps.backoffice.llmhost.manifest.enum.SAMLLMHostEngine` value.
    :param task: A :class:`~smarter.apps.backoffice.llmhost.manifest.enum.SAMLLMHostTask` value.
    :returns: True if the engine serves any task, or this one.
    """
    tasks = ENGINE_RULES[engine]["tasks"]
    if tasks is None:
        return True
    return task in tasks


def engine_supports_api_key(engine: str) -> bool:
    """
    Return whether an engine authenticates requests with an API key.

    :param engine: A :class:`~smarter.apps.backoffice.llmhost.manifest.enum.SAMLLMHostEngine` value.
    :returns: True for vllm, sglang, llama_cpp and tei.
    """
    return bool(ENGINE_RULES[engine]["apiKey"])


def choice(value: Optional[str], choices: list[str], field: str) -> str:
    """
    Return the choice that ``value`` matches, case-insensitively.

    :param value: The value. None is treated as an empty string.
    :param choices: The permitted values.
    :param field: The field's name, for the error message.
    :returns: The matching choice, as it is spelled in ``choices``.
    :raises SAMValidationError: if ``value`` is not one of ``choices``.
    """
    value = str(value or "").strip().lower()
    lowered = {c.lower(): c for c in choices}
    if value not in lowered:
        raise SAMValidationError(f"{field}: must be one of {choices}, not '{value}'.")
    return lowered[value]


def quantity(value: Optional[str], field: str) -> Optional[str]:
    """
    Return ``value`` if it is a Kubernetes resource quantity, e.g. ``24Gi``.

    :param value: The value, or None.
    :param field: The field's name, for the error message.
    :returns: The value, stripped, or None if it is None.
    :raises SAMValidationError: if ``value`` is not a Kubernetes quantity.
    """
    if value is None:
        return None
    value = str(value).strip()
    if not re.match(K8S_QUANTITY_PATTERN, value):
        raise SAMValidationError(f"{field}: '{value}' is not a Kubernetes quantity, e.g. 500m, 4 or 24Gi.")
    return value


class LLMHostBaseModel(AbstractSAMSpecBase):
    """
    Base class of the models in an LLMHost's ``spec``.

    Unknown fields are rejected, to catch typos.
    """

    model_config = ConfigDict(extra="forbid")


# --- spec.model -----------------------------------------------------------------------


class SAMLLMHostModelCapabilities(LLMHostBaseModel):
    """
    The features that a model supports, such as tool calls or images.

    Informational, for discovery and for the LLMClients that use it.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".model.capabilities"

    streaming: bool = Field(default=True, description="Whether the model can stream its responses.")
    functionCalling: bool = Field(
        default=False,
        description=(
            "Whether the model supports tool calls. Some engines also require args, e.g. vLLM's "
            "--enable-auto-tool-choice and --tool-call-parser."
        ),
    )
    vision: bool = Field(default=False, description="Whether the model accepts images.")
    reasoning: bool = Field(default=False, description="Whether the model reasons before it answers.")


class SAMLLMHostModel(LLMHostBaseModel):
    """The model that an LLMHost serves, and the source of its weights."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".model"

    source: Literal[tuple(SAMLLMHostModelSource.all())] = Field(  # type: ignore[valid-type]
        default=SAMLLMHostModelSource.HUGGINGFACE.value,
        description=f"Where the weights come from. One of: {SAMLLMHostModelSource.all()}.",
    )
    repository: str = Field(
        ...,
        description=(
            "The model, in the source's terms: a Hugging Face repository id, "
            "e.g. Qwen/Qwen3-8B; an Ollama tag, e.g. llama3.1:8b; an S3 prefix, e.g. s3://bucket/models/qwen3; "
            "a URL; or, for pvc, a path within the volume."
        ),
    )
    revision: Optional[str] = Field(
        default=None,
        description=(
            "A Hugging Face branch, tag or commit SHA. "
            "Pin a commit SHA for reproducible deployments. Defaults to main."
        ),
    )
    file: Optional[str] = Field(
        default=None,
        description=(
            "A single weights file within the repository, e.g. a GGUF file for "
            "llama_cpp. For ollama with a Hugging Face source, the quantization tag, e.g. Q4_K_M."
        ),
    )
    servedName: Optional[str] = Field(
        default=None,
        description=(
            "The model name that clients send in their requests. "
            "Defaults to the LLMHost's name. Ollama always uses repository."
        ),
    )
    task: Literal[tuple(SAMLLMHostTask.all())] = Field(  # type: ignore[valid-type]
        default=SAMLLMHostTask.TEXT_GENERATION.value,
        description=f"The task that the model performs. One of: {SAMLLMHostTask.all()}.",
    )
    tokenSecret: Optional[str] = Field(
        default=None,
        description=(
            "The name of a Smarter Secret with a Hugging Face access token, "
            "for gated models, e.g. Llama and Gemma. You must also accept the model's license on huggingface.co."
        ),
    )
    license: Optional[str] = Field(default=None, description="The license of the model's weights, e.g. apache-2.0.")
    architecture: Optional[str] = Field(
        default=None, description="The architecture of the model, e.g. llama, qwen3 or gemma3."
    )
    parameterCount: Optional[int] = Field(default=None, ge=0, description="The number of parameters of the model.")
    contextWindow: Optional[int] = Field(
        default=None,
        ge=0,
        description="The largest context that the model supports, in tokens.",
    )
    embeddingDimensions: Optional[int] = Field(
        default=None, ge=0, description="The number of dimensions of the vectors that an embedding model returns."
    )
    quantization: Literal[tuple(SAMLLMHostQuantization.all())] = Field(  # type: ignore[valid-type]
        default=SAMLLMHostQuantization.NONE.value,
        description=f"The precision of the weights. One of: {SAMLLMHostQuantization.all()}.",
    )
    capabilities: SAMLLMHostModelCapabilities = Field(
        default_factory=SAMLLMHostModelCapabilities,
        description="The features that the model supports, such as tool calls or images. Informational.",
    )

    @field_validator("source", mode="before")
    @classmethod
    def validate_source(cls, v: str) -> str:
        """
        Validate model.source: one of the model sources, case-insensitively.

        :param v: The value.
        :returns: The matching choice.
        :raises SAMValidationError: if it is not one.
        """
        return choice(v, SAMLLMHostModelSource.all(), "model.source")

    @field_validator("task", mode="before")
    @classmethod
    def validate_task(cls, v: str) -> str:
        """
        Validate model.task: one of the tasks, case-insensitively.

        :param v: The value.
        :returns: The matching choice.
        :raises SAMValidationError: if it is not one.
        """
        return choice(v, SAMLLMHostTask.all(), "model.task")

    @field_validator("quantization", mode="before")
    @classmethod
    def validate_quantization(cls, v: str) -> str:
        """
        Validate model.quantization: one of the quantizations, case-insensitively.

        :param v: The value.
        :returns: The matching choice.
        :raises SAMValidationError: if it is not one.
        """
        return choice(v, SAMLLMHostQuantization.all(), "model.quantization")

    @field_validator("repository")
    @classmethod
    def validate_repository(cls, v: str) -> str:
        """
        Validate model.repository: required, and free of whitespace and shell characters.

        :param v: The value.
        :returns: The repository, stripped.
        :raises SAMValidationError: if it is empty, or contains whitespace or shell characters.
        """
        v = (v or "").strip()
        if not v:
            raise SAMValidationError("model.repository: is required.")
        if any(c in v for c in "\n\r\t \"'`$;&|<>"):
            raise SAMValidationError(f"model.repository: '{v}' contains whitespace or shell characters.")
        return v

    @field_validator("revision", "file", "servedName")
    @classmethod
    def validate_token(cls, v: Optional[str]) -> Optional[str]:
        """
        Validate model.revision, model.file and model.servedName: free of whitespace and shell characters.

        :param v: The value.
        :returns: The value, stripped, or None if it is None or empty.
        :raises SAMValidationError: if the value contains whitespace or shell characters.
        """
        if v is None:
            return None
        v = str(v).strip()
        if any(c in v for c in "\n\r\t \"'`$;&|<>"):
            raise SAMValidationError(f"'{v}' contains whitespace or shell characters.")
        return v or None

    @model_validator(mode="after")
    def validate_source_fields(self) -> "SAMLLMHostModel":
        """
        Validate the fields that depend on the source and the task.

        :returns: The validated model.
        :raises SAMValidationError: If the repository doesn't have the source's form, a source other than huggingface
            has a revision, or an embedding model has function calling.
        """
        self._validate_repository_for_source()
        if self.revision and self.source != SAMLLMHostModelSource.HUGGINGFACE.value:
            raise SAMValidationError("model.revision: applies only when source is huggingface.")
        if self.task == SAMLLMHostTask.EMBEDDING.value and self.capabilities.functionCalling:
            raise SAMValidationError("model.capabilities.functionCalling: does not apply to embedding models.")
        return self

    def _validate_repository_for_source(self) -> None:
        """
        Validate that ``repository`` has the form that ``source`` expects.

        :raises SAMValidationError: when the repository is not a Hugging Face repository id, an
            s3:// URI, an http(s):// URL or a relative path, for each of those sources.
        """
        if self.source == SAMLLMHostModelSource.HUGGINGFACE.value:
            if not re.match(r"^[A-Za-z0-9][\w.-]*/[\w.-]+$", self.repository):
                raise SAMValidationError(
                    f"model.repository: '{self.repository}' is not a Hugging Face repository id, e.g. Qwen/Qwen3-8B."
                )
        elif self.source == SAMLLMHostModelSource.S3.value:
            if not self.repository.startswith("s3://"):
                raise SAMValidationError("model.repository: must be an s3:// URI when source is s3.")
        elif self.source == SAMLLMHostModelSource.URL.value:
            if not re.match(r"^https?://", self.repository):
                raise SAMValidationError("model.repository: must be an http(s):// URL when source is url.")
        elif self.source == SAMLLMHostModelSource.PVC.value:
            if self.repository.startswith("/") or ".." in self.repository.split("/"):
                raise SAMValidationError("model.repository: must be a relative path within the volume.")


# --- spec.engine ----------------------------------------------------------------------


class SAMLLMHostEngineConfig(LLMHostBaseModel):
    """
    The inference server that runs the model.

    The common settings, e.g. ``contextLength``, are translated into each engine's own
    arguments, e.g. vLLM's ``--max-model-len`` and llama.cpp's ``--ctx-size``. ``args`` and
    ``env`` are passed to the engine as they are, for everything else.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".engine"

    name: Literal[tuple(SAMLLMHostEngine.all())] = Field(  # type: ignore[valid-type]
        ...,
        description=f"The inference server that runs the model. One of: {SAMLLMHostEngine.all()}.",
    )
    image: Optional[str] = Field(
        default=None,
        description=(
            "The container image. Defaults to the engine's official image. "
            "Pin a version in production. Required for custom."
        ),
    )
    apiFormat: Literal[tuple(SAMLLMHostApiFormat.all())] = Field(  # type: ignore[valid-type]
        default=SAMLLMHostApiFormat.OPENAI_COMPATIBLE.value,
        description=f"The format of the API that the server offers. One of: {SAMLLMHostApiFormat.all()}.",
    )
    port: Optional[int] = Field(
        default=None,
        ge=1,
        le=65535,
        description="The container port. Defaults to the engine's port. Required for custom.",
    )
    command: Optional[list[str]] = Field(
        default=None,
        description="The command that replaces the image's entrypoint. Used with custom engines.",
    )
    contextLength: Optional[int] = Field(
        default=None,
        ge=1,
        description="The largest context for which the server allocates memory, in tokens.",
    )
    tensorParallelSize: Optional[int] = Field(
        default=None,
        ge=1,
        le=MAX_GPU_COUNT,
        description="The number of GPUs across which each replica splits the model.",
    )
    gpuMemoryUtilization: Optional[float] = Field(
        default=None,
        gt=0.0,
        le=1.0,
        description="The fraction of the GPU's memory that the server may use, from 0 to 1.",
    )
    dtype: Optional[str] = Field(
        default=None, description="The number format in which the weights are loaded, e.g. auto, bfloat16 or float16."
    )
    maxConcurrentRequests: Optional[int] = Field(
        default=None,
        ge=1,
        description="The number of requests that one replica serves at the same time.",
    )
    trustRemoteCode: bool = Field(
        default=False,
        description=(
            "Whether to run Python code from the model's repository. Enable it only for repositories that you " "trust."
        ),
    )
    args: list[str] = Field(
        default_factory=list,
        description="Additional command-line arguments for the server, passed to it unchanged.",
    )
    env: dict[str, str] = Field(
        default_factory=dict,
        description="Additional environment variables for the server.",
    )

    @field_validator("name", mode="before")
    @classmethod
    def validate_name(cls, v: str) -> str:
        """
        Validate engine.name: one of the engines, case-insensitively.

        :param v: The value.
        :returns: The matching choice.
        :raises SAMValidationError: if it is not one.
        """
        return choice(v, SAMLLMHostEngine.all(), "engine.name")

    @field_validator("apiFormat", mode="before")
    @classmethod
    def validate_api_format(cls, v: str) -> str:
        """
        Validate engine.apiFormat: one of the API formats, case-insensitively.

        :param v: The value.
        :returns: The matching choice.
        :raises SAMValidationError: if it is not one.
        """
        return choice(v, SAMLLMHostApiFormat.all(), "engine.apiFormat")

    @field_validator("args")
    @classmethod
    def validate_args(cls, v: list[str]) -> list[str]:
        """
        Validate engine.args: at most ``MAX_ARGS`` of them.

        :param v: The value.
        :returns: The arguments, as strings.
        :raises SAMValidationError: if there are more.
        """
        if len(v) > MAX_ARGS:
            raise SAMValidationError(f"engine.args: at most {MAX_ARGS} are permitted.")
        return [str(arg) for arg in v]

    @field_validator("env")
    @classmethod
    def validate_env(cls, v: dict[str, str]) -> dict[str, str]:
        """
        Validate engine.env: valid environment variable names, none with the reserved ``SMARTER_`` prefix.

        :param v: The value.
        :returns: The variables, with their values as strings.
        :raises SAMValidationError: if a name is invalid, or reserved.
        """
        for key in v:
            if not re.match(ENV_NAME_PATTERN, key):
                raise SAMValidationError(f"engine.env: '{key}' is not a valid environment variable name.")
            if key.startswith("SMARTER_"):
                raise SAMValidationError(f"engine.env: '{key}': the SMARTER_ prefix is reserved.")
        return {key: str(value) for key, value in v.items()}

    @model_validator(mode="after")
    def validate_custom(self) -> "SAMLLMHostEngineConfig":
        """
        Validate the custom engine: it requires engine.image and engine.port, and only it takes engine.command.

        :returns: The engine config.
        :raises SAMValidationError: if a custom engine lacks an image or port, or another engine has a command.
        """
        if self.name == SAMLLMHostEngine.CUSTOM.value and (not self.image or not self.port):
            raise SAMValidationError("engine.image and engine.port: are required when engine.name is custom.")
        if self.command is not None and self.name != SAMLLMHostEngine.CUSTOM.value:
            raise SAMValidationError("engine.command: applies only when engine.name is custom. Use engine.args.")
        return self


# --- spec.resources, spec.storage, spec.network ---------------------------------------


class SAMLLMHostResources(LLMHostBaseModel):
    """
    The GPUs, CPU and memory that each replica, one pod, requests.

    These are the pod's resource requests, not a node's capacity. They must fit a node of the
    LLMHost's compute, which also determines the GPU model.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".resources"

    gpuCount: int = Field(
        default=0,
        ge=0,
        le=MAX_GPU_COUNT,
        description="The number of GPUs of each replica. With 0, the model runs on the CPU.",
    )
    gpuResource: str = Field(
        default=DEFAULT_GPU_RESOURCE,
        description="The Kubernetes extended resource that represents a GPU, e.g. nvidia.com/gpu.",
    )
    vramRequiredGb: Optional[int] = Field(
        default=None,
        ge=0,
        description="The GPU memory that the model requires, in GB. Informational.",
    )
    cpu: Optional[str] = Field(default=None, description="The CPU request of each pod, e.g. 4 or 3500m.")
    memory: Optional[str] = Field(default=None, description="The memory request and limit of each pod, e.g. 24Gi.")
    shmSize: str = Field(
        default=DEFAULT_SHM_SIZE,
        description="The size of the shared memory volume, /dev/shm, of each pod.",
    )
    nodeSelector: dict[str, str] = Field(
        default_factory=dict, description="Additional labels that a node must have for the pods to run on it."
    )
    tolerations: list[SmarterDictType] = Field(
        default_factory=list,
        description=(
            "The Kubernetes tolerations of the pods. If gpuCount is more than 0, a toleration of the gpuResource "
            "taint is added."
        ),
    )
    serviceAccountName: Optional[str] = Field(
        default=None,
        description="The Kubernetes service account of the pods, e.g. one whose IAM role can read an S3 model source.",
    )

    @field_validator("cpu", "memory", "shmSize")
    @classmethod
    def validate_quantity(cls, v: Optional[str], info) -> Optional[str]:
        """
        Validate resources.cpu, resources.memory and resources.shmSize: Kubernetes quantities.

        :param v: The value.
        :param info: Pydantic's validation info, which names the field.
        :returns: The quantity, stripped, or None.
        :raises SAMValidationError: if it is not a Kubernetes quantity.
        """
        return quantity(v, f"resources.{info.field_name}")


class SAMLLMHostStorage(LLMHostBaseModel):
    """
    The volume that holds the model's weights: a PersistentVolumeClaim, mounted at /models.

    It caches the weights, so that a restarted server does not download them again. The
    cluster's storage class provisions its PersistentVolume.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".storage"

    size: str = Field(
        default=DEFAULT_STORAGE_SIZE, description="The size of the volume that holds the model's weights, e.g. 50Gi."
    )
    storageClass: Optional[str] = Field(
        default=None, description="The Kubernetes storage class of the volume. Defaults to the cluster's default class."
    )
    accessMode: Literal[tuple(SAMLLMHostStorageAccessMode.all())] = Field(  # type: ignore[valid-type]
        default=SAMLLMHostStorageAccessMode.READ_WRITE_ONCE.value,
        description=f"The access mode of the volume. One of: {SAMLLMHostStorageAccessMode.all()}.",
    )
    existingClaim: Optional[str] = Field(
        default=None,
        description=(
            "An existing PersistentVolumeClaim to mount, instead of " "creating one. Required when model.source is pvc."
        ),
    )
    retain: bool = Field(
        default=True,
        description=(
            "Whether to keep the volume, and the weights on it, when the LLMHost is undeployed. The volume is "
            "always deleted with the LLMHost."
        ),
    )

    @field_validator("size")
    @classmethod
    def validate_size(cls, v: str) -> str:
        """
        Validate storage.size: a Kubernetes quantity, e.g. ``50Gi``.

        :param v: The value.
        :returns: The size, stripped.
        :raises SAMValidationError: if it is not one.
        """
        return quantity(v, "storage.size")  # type: ignore[return-value]

    @field_validator("accessMode", mode="before")
    @classmethod
    def validate_access_mode(cls, v: str) -> str:
        """
        Validate storage.accessMode: one of the access modes, case-insensitively.

        :param v: The value.
        :returns: The matching choice.
        :raises SAMValidationError: if it is not one.
        """
        return choice(v, SAMLLMHostStorageAccessMode.all(), "storage.accessMode")


class SAMLLMHostNetwork(LLMHostBaseModel):
    """
    How clients reach an LLMHost.

    It is always reachable inside the cluster, at its Service. With ``ingress``, it is also
    reachable at ``https://<hostname>``, with a TLS certificate from cert-manager. A public
    endpoint requires an API key, unless ``allowUnauthenticated``.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".network"

    ingress: bool = Field(
        default=False,
        description="Whether to create an Ingress, which makes the LLMHost reachable from outside the cluster.",
    )
    hostname: Optional[str] = Field(
        default=None,
        description=("The Ingress hostname. " "Defaults to <name>.llmhost.<account number>.<environment API domain>."),
    )
    apiKeySecret: Optional[str] = Field(
        default=None,
        description=(
            "The name of a Smarter Secret with the API key that clients "
            "must send as a Bearer token. If omitted, Smarter generates one when the LLMHost is launched, and "
            "stores it in the Secret llmhost_<name>_api_key."
        ),
    )
    allowUnauthenticated: bool = Field(
        default=False,
        description=(
            "Whether to permit an Ingress for an engine that does not authenticate requests, e.g. tgi or ollama. "
            "Anyone who knows the hostname can then use the model."
        ),
    )

    @field_validator("hostname")
    @classmethod
    def validate_hostname(cls, v: Optional[str]) -> Optional[str]:
        """
        Validate network.hostname: a valid hostname.

        :param v: The value.
        :returns: The hostname, stripped and lower cased, or None.
        :raises SAMValidationError: if it is not one.
        """
        if v is None:
            return None
        v = v.strip().lower()
        if not re.match(HOSTNAME_PATTERN, v):
            raise SAMValidationError(f"network.hostname: '{v}' is not a valid hostname.")
        return v


class SAMLLMHostScaling(LLMHostBaseModel):
    """The number of replicas that serve the model."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".scaling"

    replicas: int = Field(
        default=DEFAULT_REPLICAS,
        ge=1,
        le=MAX_REPLICAS,
        description="The number of replicas. More than one requires the storage.accessMode ReadWriteMany or ReadOnlyMany.",
    )


class SAMLLMHostHealthCheck(LLMHostBaseModel):
    """The Kubernetes probes that decide when a replica is ready."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".healthCheck"

    path: Optional[str] = Field(
        default=None,
        description="The HTTP health path. Defaults to the engine's, e.g. /health.",
    )
    startupTimeoutSeconds: int = Field(
        default=DEFAULT_STARTUP_TIMEOUT_SECONDS,
        ge=60,
        le=6 * 3600,
        description=(
            "The time the server has to download and load the "
            "weights before it is restarted. Large models need more."
        ),
    )
    periodSeconds: int = Field(
        default=DEFAULT_PERIOD_SECONDS,
        ge=1,
        le=300,
        description="The number of seconds between probes.",
    )

    @field_validator("path")
    @classmethod
    def validate_path(cls, v: Optional[str]) -> Optional[str]:
        """
        Validate healthCheck.path: it starts with ``/``.

        :param v: The value.
        :returns: The path, or None.
        :raises SAMValidationError: if it does not.
        """
        if v is not None and not v.startswith("/"):
            raise SAMValidationError("healthCheck.path: must start with /.")
        return v


# --- spec ---------------------------------------------------------------------------


class SAMLLMHostSpec(LLMHostBaseModel, AbstractSAMOwnedSpecBase):
    """The ``spec`` of an LLMHost manifest: the model, the server that runs it, and the resources that it needs."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    model: SAMLLMHostModel = Field(..., description="The model to serve, and the source of its weights.")
    engine: SAMLLMHostEngineConfig = Field(..., description="The inference server that runs the model.")
    compute: Optional[str] = Field(
        default=None,
        description=(
            "The LLMHostCompute that the LLMHost runs on, e.g. gpu_l4_1x. "
            "Defaults to the cheapest one that its resources fit."
        ),
    )
    resources: SAMLLMHostResources = Field(
        default_factory=SAMLLMHostResources, description="The GPUs, CPU and memory of each replica."
    )
    storage: SAMLLMHostStorage = Field(
        default_factory=SAMLLMHostStorage, description="The volume that holds the model's weights."
    )
    network: SAMLLMHostNetwork = Field(default_factory=SAMLLMHostNetwork, description="How clients reach the LLMHost.")
    scaling: SAMLLMHostScaling = Field(
        default_factory=SAMLLMHostScaling, description="The number of replicas that serve the model."
    )
    healthCheck: SAMLLMHostHealthCheck = Field(
        default_factory=SAMLLMHostHealthCheck, description="The probes that decide when a replica is ready."
    )

    @model_validator(mode="after")
    def validate_compatibility(self) -> "SAMLLMHostSpec":
        """
        Validate that the model, engine, storage and network work together.

        :returns: The validated model.
        :raises SAMValidationError: If the engine can't load or serve the model, or doesn't speak the api format, the
            GPU settings don't match the resources, several replicas share a ``ReadWriteOnce`` volume, or a public
            Ingress would not be authenticated.
        """
        engine = self.engine.name
        self._validate_engine_loads_model(engine)
        self._validate_engine_api_format(engine)
        self._validate_gpu_settings()
        if (
            self.scaling.replicas > 1
            and self.storage.accessMode == SAMLLMHostStorageAccessMode.READ_WRITE_ONCE.value
            and not self.storage.existingClaim
        ):
            raise SAMValidationError(
                "scaling.replicas: more than one replica requires storage.accessMode ReadWriteMany or ReadOnlyMany."
            )
        self._validate_network_authentication(engine)
        return self

    def _validate_engine_loads_model(self, engine: str) -> None:
        """
        Validate that the engine can load and serve the model, on the resources and storage given.

        :param engine: The engine's name.
        :raises SAMValidationError: when the engine can't load the model's source, can't serve its
            task, needs a single weights file or a GPU that the spec doesn't give, or when a pvc
            source has no existing claim.
        """
        source = self.model.source
        rules = ENGINE_RULES[engine]
        if source not in rules["sources"]:
            raise SAMValidationError(
                f"model.source: engine {engine} cannot load source {source}. It supports: {sorted(rules['sources'])}."
            )
        if not engine_supports_task(engine, self.model.task):
            raise SAMValidationError(f"model.task: engine {engine} cannot serve {self.model.task} models.")
        if rules.get("requiresFile") and not self.model.file and source != SAMLLMHostModelSource.URL.value:
            raise SAMValidationError(f"model.file: engine {engine} requires a single weights file, e.g. a GGUF file.")
        if rules.get("requiresGpu") and not self.resources.gpuCount and not self.engine.image:
            raise SAMValidationError(
                f"resources.gpuCount: engine {engine} requires a GPU. For CPU, use llama_cpp or ollama, "
                "or set engine.image to a CPU build."
            )
        if source == SAMLLMHostModelSource.PVC.value and not self.storage.existingClaim:
            raise SAMValidationError("storage.existingClaim: is required when model.source is pvc.")

    def _validate_engine_api_format(self, engine: str) -> None:
        """
        Validate that the engine speaks ``engine.apiFormat``.

        :param engine: The engine's name.
        :raises SAMValidationError: when ollama is given a format other than openai_compatible or
            ollama_native, or ollama_native is given to an engine other than ollama or custom.
        """
        if engine == SAMLLMHostEngine.OLLAMA.value and self.engine.apiFormat not in (
            SAMLLMHostApiFormat.OPENAI_COMPATIBLE.value,
            SAMLLMHostApiFormat.OLLAMA_NATIVE.value,
        ):
            raise SAMValidationError("engine.apiFormat: ollama speaks openai_compatible or ollama_native.")
        if self.engine.apiFormat == SAMLLMHostApiFormat.OLLAMA_NATIVE.value and engine not in (
            SAMLLMHostEngine.OLLAMA.value,
            SAMLLMHostEngine.CUSTOM.value,
        ):
            raise SAMValidationError(f"engine.apiFormat: {engine} does not speak ollama_native.")

    def _validate_gpu_settings(self) -> None:
        """
        Validate the engine's GPU settings against ``resources.gpuCount``.

        :raises SAMValidationError: when ``engine.tensorParallelSize`` exceeds the GPU count, or
            ``engine.gpuMemoryUtilization`` is set without a GPU.
        """
        if self.engine.tensorParallelSize and self.engine.tensorParallelSize > max(self.resources.gpuCount, 1):
            raise SAMValidationError("engine.tensorParallelSize: cannot exceed resources.gpuCount.")
        if self.engine.gpuMemoryUtilization and not self.resources.gpuCount:
            raise SAMValidationError("engine.gpuMemoryUtilization: requires resources.gpuCount > 0.")

    def _validate_network_authentication(self, engine: str) -> None:
        """
        Validate that a public Ingress, or an API key, is used only with an engine that authenticates requests.

        :param engine: The engine's name.
        :raises SAMValidationError: when the engine doesn't support API keys, and the spec has an
            Ingress that isn't explicitly unauthenticated, or names an API key Secret.
        """
        if self.network.ingress and not self.network.allowUnauthenticated and not engine_supports_api_key(engine):
            raise SAMValidationError(
                f"network.ingress: engine {engine} does not authenticate requests, so a public Ingress would let "
                "anyone use the model. Use an engine that supports API keys, e.g. vllm, or set "
                "network.allowUnauthenticated: true."
            )
        if self.network.apiKeySecret and not engine_supports_api_key(engine):
            raise SAMValidationError(f"network.apiKeySecret: engine {engine} does not support API keys.")


__all__ = [
    "ENGINE_RULES",
    "SAMLLMHostEngineConfig",
    "SAMLLMHostHealthCheck",
    "SAMLLMHostModel",
    "SAMLLMHostModelCapabilities",
    "SAMLLMHostNetwork",
    "SAMLLMHostResources",
    "SAMLLMHostScaling",
    "SAMLLMHostSpec",
    "SAMLLMHostStorage",
    "engine_supports_api_key",
    "engine_supports_task",
]
