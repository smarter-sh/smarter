"""
Provides the choices of the fields of an LLMHost manifest, and the statuses and events of an LLMHost.

An LLMHost separates *what* is served from *how* it is served, so that no single model hub or inference server is baked
into the manifest:

- :class:`SAMLLMHostModelSource`: where the weights come from, e.g. Hugging Face, the Ollama library, S3, a URL, or a
  pre-populated volume.
- :class:`SAMLLMHostEngine`: the inference server that loads the weights and exposes an API, e.g. vLLM or llama.cpp.
- :class:`SAMLLMHostApiFormat`: the wire protocol that the inference server speaks.
"""

from smarter.common.enum import SmarterEnumAbstract


class SAMLLMHostModelSource(SmarterEnumAbstract):
    """
    Where an LLMHost's model weights come from.

    - ``huggingface``: a Hugging Face Hub repository, e.g. ``meta-llama/Llama-3.1-8B-Instruct``.
      The inference engine downloads it, with the optional ``tokenSecret`` for gated models.
    - ``ollama``: an Ollama library tag, e.g. ``llama3.1:8b``. Requires the ollama engine.
    - ``s3``: an S3 prefix, e.g. ``s3://bucket/models/llama``, copied to the model volume by an
      init container. Credentials come from the pod's service account (IRSA).
    - ``url``: a single file, e.g. a GGUF file, downloaded to the model volume by an init container.
    - ``pvc``: weights already on a PersistentVolumeClaim, named by ``storage.existingClaim``.
      ``repository`` is the path within the volume.
    """

    HUGGINGFACE = "huggingface"
    """A repository of the Hugging Face Hub."""

    OLLAMA = "ollama"
    """A tag of the Ollama library."""

    S3 = "s3"
    """A prefix of an S3 bucket."""

    URL = "url"
    """One file at a url."""

    PVC = "pvc"
    """A path on an existing PersistentVolumeClaim."""

    @classmethod
    def downloaded(cls) -> list[str]:
        """
        Return the sources that an init container copies to the model volume.

        :returns: Their values: ``s3`` and ``url``.
        """
        return [cls.S3.value, cls.URL.value]

    @classmethod
    def local(cls) -> list[str]:
        """
        Return the sources that the engine loads from a path on the model volume.

        :returns: Their values: ``s3``, ``url`` and ``pvc``.
        """
        return [cls.S3.value, cls.URL.value, cls.PVC.value]


class SAMLLMHostEngine(SmarterEnumAbstract):
    """
    The inference server that loads an LLMHost's weights and exposes an API.

    - ``vllm``: `vLLM <https://github.com/vllm-project/vllm>`_, high-throughput GPU serving.
    - ``tgi``: Hugging Face `Text Generation Inference <https://github.com/huggingface/text-generation-inference>`_.
    - ``sglang``: `SGLang <https://github.com/sgl-project/sglang>`_.
    - ``llama_cpp``: `llama.cpp <https://github.com/ggml-org/llama.cpp>`_'s ``llama-server``, for GGUF
      models, on CPU or GPU.
    - ``ollama``: `Ollama <https://ollama.com/>`_, for GGUF models, on CPU or GPU.
    - ``tei``: Hugging Face `Text Embeddings Inference <https://github.com/huggingface/text-embeddings-inference>`_,
      for embedding models.
    - ``custom``: any other container image, configured with ``engine.image``, ``engine.port`` and
      ``engine.args``.
    """

    VLLM = "vllm"
    """The server of the vLLM project.

    It requires a GPU, unless ``engine.image`` is a CPU build.
    """

    TGI = "tgi"
    """Hugging Face's Text Generation Inference.

    It serves text generation only.
    """

    SGLANG = "sglang"
    """The server of the SGLang project.

    It requires a GPU, unless ``engine.image`` is a CPU build.
    """

    LLAMA_CPP = "llama_cpp"
    """The ``llama-server`` of the llama.cpp project.

    It loads one GGUF file.
    """

    OLLAMA = "ollama"
    """The Ollama server."""

    TEI = "tei"
    """Hugging Face's Text Embeddings Inference.

    It serves embeddings only.
    """

    CUSTOM = "custom"
    """Another container image, which the manifest configures."""


class SAMLLMHostApiFormat(SmarterEnumAbstract):
    """
    The wire protocol that an LLMHost's inference server speaks.

    - ``openai_compatible``: the OpenAI ``/v1/chat/completions``, ``/v1/completions`` and
      ``/v1/embeddings`` API. Every built-in engine speaks it.
    - ``huggingface``: the Hugging Face ``/generate`` API, of TGI.
    - ``ollama_native``: Ollama's ``/api/chat`` API.
    - ``custom``: anything else.
    """

    OPENAI_COMPATIBLE = "openai_compatible"
    """The OpenAI api."""

    HUGGINGFACE = "huggingface"
    """Hugging Face's ``/generate`` api."""

    OLLAMA_NATIVE = "ollama_native"
    """Ollama's own ``/api/chat`` api.

    Only the ollama and custom engines speak it.
    """

    CUSTOM = "custom"
    """Another protocol."""


class SAMLLMHostTask(SmarterEnumAbstract):
    """
    What an LLMHost's model does.

    - ``text-generation``: chat and completions.
    - ``embedding``: vector embeddings.
    """

    TEXT_GENERATION = "text-generation"
    """Chat and completions."""

    EMBEDDING = "embedding"
    """Vector embeddings."""


class SAMLLMHostQuantization(SmarterEnumAbstract):
    """
    The numeric precision or compression of an LLMHost's weights.

    It is informational, and is used to estimate the GPU memory that a model requires.
    It does not change how the engine loads the weights: use ``engine.dtype`` or ``engine.args``.
    """

    NONE = "none"
    """Not quantized, or unknown.

    It is estimated at 2 bytes per parameter.
    """

    FP32 = "fp32"
    """32-bit floating point."""

    FP16 = "fp16"
    """16-bit floating point."""

    BF16 = "bf16"
    """16-bit brain floating point, which most models are released in."""

    FP8 = "fp8"
    """8-bit floating point."""

    MXFP4 = "mxfp4"
    """4-bit microscaling floating point."""

    INT8 = "int8"
    """8-bit integers."""

    INT4 = "int4"
    """4-bit integers."""

    GGUF = "gguf"
    """A GGUF file of llama.cpp and Ollama, estimated as one of the 4-bit quantizations."""

    AWQ = "awq"
    """Activation-aware weight quantization, to 4 bits."""

    GPTQ = "gptq"
    """GPTQ, a post-training quantization, to 4 bits."""

    @classmethod
    def bytes_per_parameter(cls, quantization: str) -> float:
        """
        Return the approximate bytes that each parameter occupies in GPU memory.

        :param quantization: One of the values.
        :returns: The bytes, e.g. 0.55 for ``int4``, or 2.0 for a value that isn't listed, such as ``bf16`` or ``none``.
        """
        return {
            cls.FP32.value: 4.0,
            cls.FP8.value: 1.0,
            cls.INT8.value: 1.0,
            cls.MXFP4.value: 0.55,
            cls.INT4.value: 0.55,
            cls.AWQ.value: 0.55,
            cls.GPTQ.value: 0.55,
            cls.GGUF.value: 0.6,
        }.get(quantization, 2.0)


class SAMLLMHostStorageAccessMode(SmarterEnumAbstract):
    """
    The Kubernetes access mode of an LLMHost's model volume.

    More than one replica requires ``ReadWriteMany`` or ``ReadOnlyMany``, unless the volume is an existing claim.
    """

    READ_WRITE_ONCE = "ReadWriteOnce"
    """One node mounts the volume, and can write to it."""

    READ_WRITE_MANY = "ReadWriteMany"
    """Many nodes mount the volume, and can write to it."""

    READ_ONLY_MANY = "ReadOnlyMany"
    """Many nodes mount the volume, and can only read it."""


class SAMLLMHostStatusEnum(SmarterEnumAbstract):
    """
    The lifecycle state of an LLMHost.

    - ``provisioning``: Smarter is adding a node to the LLMHost's compute's node group, and the
      pods wait for it to join the cluster.
    - ``pending``: deployed, and waiting for the pods to be scheduled.
    - ``downloading``: an init container is copying the weights to the model volume.
    - ``deploying``: the inference server is starting, downloading or loading the weights.
    - ``active``: every replica is ready.
    - ``degraded``: some, but not all, replicas are ready, or the health check fails.
    - ``inactive``: not deployed, e.g. after undeploy.
    - ``error``: the deployment failed, e.g. the image cannot be pulled, or the server crashes.
    """

    PROVISIONING = "provisioning"
    """Smarter is adding a node for it."""

    PENDING = "pending"
    """Its pods wait to be scheduled."""

    DOWNLOADING = "downloading"
    """An init container is copying the weights."""

    DEPLOYING = "deploying"
    """The inference server is starting."""

    ACTIVE = "active"
    """Every replica is ready."""

    DEGRADED = "degraded"
    """It serves, but some replicas aren't ready, or the health check fails."""

    INACTIVE = "inactive"
    """It is not deployed."""

    ERROR = "error"
    """Its deployment failed."""

    @classmethod
    def deployed(cls) -> list[str]:
        """
        Return the states in which the LLMHost's Kubernetes resources may exist, and so may use nodes.

        ``error`` is included: e.g. a pod whose image cannot be pulled still holds its node. Status checks correct it to
        ``inactive`` if the resources do not exist.

        :returns: Every state but ``inactive``.
        """
        return [
            cls.PROVISIONING.value,
            cls.PENDING.value,
            cls.DOWNLOADING.value,
            cls.DEPLOYING.value,
            cls.ACTIVE.value,
            cls.DEGRADED.value,
            cls.ERROR.value,
        ]


class SAMLLMHostQueuedMessage(SmarterEnumAbstract):
    """
    The status message of an LLMHost, or an LLMHostCompute, whose change is queued for the infrastructure worker.

    The web server checks a change, records one of these as the status message, and queues the task that
    makes it (:mod:`smarter.apps.backoffice.llmhost.tasks`). The task's own status, or its failure, replaces it.
    """

    LAUNCH = "Launch queued."
    """An LLMHost whose ``launch_llmhost`` task is queued."""

    UNDEPLOY = "Undeploy queued."
    """An LLMHost whose ``destroy_llmhost`` task is queued."""

    DELETE = "Delete queued."
    """An LLMHost whose ``delete_llmhost`` task is queued."""

    RECONCILE = "Reconcile queued."
    """An LLMHostCompute whose ``reconcile_llmhost_compute`` task is queued."""


class SAMLLMHostEventType(SmarterEnumAbstract):
    """
    The type of an event in an LLMHost's lifecycle.

    Smarter records each one as an :class:`~smarter.apps.backoffice.llmhost.models.LLMHostEvent`, from which the reports
    compute uptime.
    """

    LAUNCHED = "launched"
    """Its Kubernetes resources were applied."""

    STATUS_CHANGED = "status_changed"
    """A status check found another status."""

    DESTROYED = "destroyed"
    """Its Kubernetes resources were deleted."""

    NODES_SCALED = "nodes_scaled"
    """Nodes were added to its compute's node group, or removed from it."""

    ERROR = "error"
    """A launch, or another change, failed."""
