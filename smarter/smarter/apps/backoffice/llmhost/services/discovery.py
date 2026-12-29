"""
Finds models to host, sizes their pods, and drafts their manifests.

Catalogs are pluggable, so that discovery is not tied to one model hub:

- :class:`BuiltinCatalog`: the example LLMHosts of the most popular open-weight models, which
  ``manage.py initialize_platform`` applies for the Smarter admin from https://github.com/smarter-sh/example-manifests.
  Offline, and ready to apply.
- :class:`HuggingFaceCatalog`: the Hugging Face Hub, through its public REST API.

A new hub is a new :class:`ModelCatalog`, registered in :data:`CATALOGS`. :func:`draft_manifest` turns any catalog's
:class:`ModelInfo` into an LLMHost manifest, sized by :func:`estimate_vram_gb` and :func:`recommend_resources`.
"""

import math
import re
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from typing import Any, Iterable, Optional, Protocol, Union
from urllib.parse import quote

import requests
from django.db.models import QuerySet

from smarter.apps.backoffice.llmhost.manifest.enum import (
    SAMLLMHostEngine,
    SAMLLMHostModelSource,
    SAMLLMHostQuantization,
    SAMLLMHostTask,
)
from smarter.apps.backoffice.llmhost.models import LLMHost, LLMHostCompute
from smarter.apps.core.journal.enum import SmarterJournalThings
from smarter.common.api import SmarterApiVersions
from smarter.lib.typing import SmarterDictType

from .compute import (
    PodRequests,
    builtin_computes,
    choose_compute,
    cpu_millicores,
    memory_mib,
)
from .exceptions import LLMHostComputeError, LLMHostDiscoveryError
from .renderer import dns_label

HF_TASKS = {
    SAMLLMHostTask.TEXT_GENERATION.value: "text-generation",
    SAMLLMHostTask.EMBEDDING.value: "feature-extraction",
}
"""The Hugging Face pipeline tag of each task."""
EMBEDDING_PIPELINE_TAGS = frozenset(["feature-extraction", "sentence-similarity"])
"""The Hugging Face pipeline tags of embedding models.

A model with any other tag is taken to generate text.
"""


@dataclass
class ModelInfo:
    """
    A model, as a catalog describes it.

    Only ``catalog``, ``source`` and ``repository`` are always set. The rest are set when the
    catalog knows them.
    """

    catalog: str
    source: str
    repository: str
    task: str = SAMLLMHostTask.TEXT_GENERATION.value
    description: Optional[str] = None
    license: Optional[str] = None
    gated: bool = False
    architecture: Optional[str] = None
    parameter_count: Optional[int] = None
    context_window: Optional[int] = None
    quantization: str = SAMLLMHostQuantization.NONE.value
    downloads: Optional[int] = None
    likes: Optional[int] = None
    tags: list[str] = field(default_factory=list)
    files: list[str] = field(default_factory=list)
    manifest: Optional[SmarterDictType] = None
    """A ready-made manifest, for built-in models."""

    def to_dict(self) -> SmarterDictType:
        """
        Return the model's fields, as a dict.

        :returns: The fields, by name.
        """
        return asdict(self)


class ModelCatalog(ABC):
    """
    A searchable collection of models.

    A subclass sets :attr:`name`, by which requests choose the catalog, and is registered in :data:`CATALOGS`.
    """

    name: str

    @abstractmethod
    def search(self, query: Optional[str] = None, task: Optional[str] = None, limit: int = 20) -> list[ModelInfo]:
        """
        Return the models that match ``query`` and ``task``, most popular first.

        :param query: Text to search for. Optional.
        :param task: A :class:`~smarter.apps.backoffice.llmhost.manifest.enum.SAMLLMHostTask` value. Optional.
        :param limit: The most models to return.
        :returns: The matching models.
        """

    @abstractmethod
    def get(self, repository: str) -> ModelInfo:
        """
        Return one model.

        :param repository: The model's repository id, or the catalog's own name for it.
        :returns: The model.
        :raises LLMHostDiscoveryError: if it does not exist.
        """


class BuiltinCatalog(ModelCatalog):
    """
    The example LLMHosts: those that the Smarter admin owns, which every account may use.

    ``manage.py initialize_platform`` applies them from the ``llmhosts/`` folder of
    https://github.com/smarter-sh/example-manifests. Each one's manifest is rebuilt from the row:
    its metadata, and the spec that it was applied with, which is ready to apply again.
    """

    name = "builtin"

    @staticmethod
    def llmhosts() -> QuerySet:
        """
        Return the Smarter admin's LLMHosts.

        :returns: The LLMHosts.
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.core.account.caching import smarter_cached_objects

        return LLMHost.objects.filter(user_profile=smarter_cached_objects.smarter_admin_user_profile)

    @staticmethod
    def to_manifest(llmhost: LLMHost) -> SmarterDictType:
        """
        Return an LLMHost's manifest, without its status.

        :param llmhost: The LLMHost.
        :returns: The manifest.
        """
        return {
            "apiVersion": SmarterApiVersions.V1,
            "kind": SmarterJournalThings.LLMHOST.value,
            "metadata": {
                "name": llmhost.name,
                "description": llmhost.description,
                "version": llmhost.version,
                "tags": llmhost.tags_list,
                "annotations": llmhost.annotations,
            },
            "spec": llmhost.spec,
        }

    def manifests(self) -> list[SmarterDictType]:
        """
        Return the example LLMHosts' manifests, sorted by name.

        :returns: The manifests.
        """
        return [self.to_manifest(llmhost) for llmhost in self.llmhosts().order_by("name") if llmhost.spec]

    @staticmethod
    def to_info(manifest: SmarterDictType) -> ModelInfo:
        """
        Convert an example LLMHost's manifest to a :class:`ModelInfo`, which carries the manifest.

        :param manifest: The LLMHost's manifest, from :meth:`to_manifest`.
        :returns: The model.
        """
        metadata = manifest.get("metadata", {})
        model = manifest.get("spec", {}).get("model", {})
        return ModelInfo(
            catalog=BuiltinCatalog.name,
            source=model.get("source", SAMLLMHostModelSource.HUGGINGFACE.value),
            repository=model["repository"],
            task=model.get("task", SAMLLMHostTask.TEXT_GENERATION.value),
            description=metadata.get("description"),
            license=model.get("license"),
            gated=bool(model.get("tokenSecret")),
            architecture=model.get("architecture"),
            parameter_count=model.get("parameterCount"),
            context_window=model.get("contextWindow"),
            quantization=model.get("quantization", SAMLLMHostQuantization.NONE.value),
            tags=list(metadata.get("tags") or []),
            manifest=manifest,
        )

    def search(self, query: Optional[str] = None, task: Optional[str] = None, limit: int = 20) -> list[ModelInfo]:
        """
        Search the example LLMHosts by name, repository and tags, case-insensitively, in name order.

        :param query: Text to search for. Optional.
        :param task: A :class:`~smarter.apps.backoffice.llmhost.manifest.enum.SAMLLMHostTask` value. Optional.
        :param limit: The most models to return.
        :returns: The matching models.
        """
        query = (query or "").lower()
        retval = []
        for manifest in self.manifests():
            info = self.to_info(manifest)
            haystack = " ".join([manifest["metadata"]["name"], info.repository, *info.tags]).lower()
            if query and query not in haystack:
                continue
            if task and info.task != task:
                continue
            retval.append(info)
        return retval[:limit]

    def get(self, repository: str) -> ModelInfo:
        """
        Return the example LLMHost whose name or model repository is ``repository``.

        :param repository: The LLMHost's name, or its model's repository id.
        :returns: The model.
        :raises LLMHostDiscoveryError: if no example LLMHost matches.
        """
        for manifest in self.manifests():
            if repository in (manifest["metadata"]["name"], manifest["spec"]["model"]["repository"]):
                return self.to_info(manifest)
        raise LLMHostDiscoveryError(f"{repository} is not a built-in LLMHost.")


class HubResponse(Protocol):
    """What :class:`HuggingFaceCatalog` reads of a response: a :class:`requests.Response`, or a fake in tests."""

    status_code: int

    def json(self) -> Any:
        """
        Return the response's parsed JSON body.

        :returns: The body.
        """


class HubSession(Protocol):
    """What :class:`HuggingFaceCatalog` uses of a session: a :class:`requests.Session`, or a fake in tests."""

    def get(self, url: str, *, params: Any = None, headers: Any = None, timeout: Any = None) -> HubResponse:
        """
        Send a GET request.

        :param url: The url.
        :param params: The query string's parameters.
        :param headers: The request's headers.
        :param timeout: How long to wait, in seconds.
        :returns: The response.
        """


class HuggingFaceCatalog(ModelCatalog):
    """
    The Hugging Face Hub.

    :param token: An access token, to read gated models' details. Optional.
    :param base_url: The Hub's URL, e.g. a mirror.
    :param session: A requests session, e.g. a mock in tests.
    """

    name = "huggingface"

    def __init__(
        self,
        token: Optional[str] = None,
        base_url: str = "https://huggingface.co",
        session: Optional[HubSession] = None,
        timeout: float = 15,
    ):
        """
        Initialize the client of the Hub.

        :param token: An access token, with which the details of gated models can be read, or None.
        :param base_url: The Hub's URL, with or without a trailing slash.
        :param session: The session that sends the requests, or None for a new one.
        :param timeout: Seconds to wait for each response.
        """
        self.token = token
        self.base_url = base_url.rstrip("/")
        self.session: HubSession = session or requests.Session()
        self.timeout = timeout

    def _get(
        self, path: str, params: Optional[Union[SmarterDictType, list[tuple[str, Any]]]] = None
    ) -> Union[SmarterDictType, list[Any]]:
        """
        Send a GET request to the Hub, with the access token if there is one.

        :param path: The url's path, e.g. ``/api/models``.
        :param params: The query string's parameters.
        :returns: The response's parsed JSON body.
        :raises LLMHostDiscoveryError: If the Hub is unavailable, or answers with an error, e.g. for a gated model.
        """
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        try:
            response = self.session.get(f"{self.base_url}{path}", params=params, headers=headers, timeout=self.timeout)
        except requests.RequestException as e:
            raise LLMHostDiscoveryError(f"Hugging Face is unavailable: {e}") from e
        if response.status_code == 404:
            raise LLMHostDiscoveryError(f"Hugging Face does not have {path}.")
        if response.status_code in (401, 403):
            raise LLMHostDiscoveryError(f"Hugging Face denied access to {path}. It may be gated: use a token.")
        if response.status_code >= 400:
            raise LLMHostDiscoveryError(f"Hugging Face returned {response.status_code} for {path}.")
        return response.json()

    @staticmethod
    def _task(pipeline_tag: Optional[str]) -> str:
        """
        Return the task of a Hugging Face pipeline tag.

        :param pipeline_tag: The tag, or None.
        :returns: ``embedding`` for the tags of :data:`EMBEDDING_PIPELINE_TAGS`, else ``text-generation``.
        """
        if pipeline_tag in EMBEDDING_PIPELINE_TAGS:
            return SAMLLMHostTask.EMBEDDING.value
        return SAMLLMHostTask.TEXT_GENERATION.value

    @staticmethod
    def _quantization(data: SmarterDictType, files: list[str]) -> str:
        """
        Infer a model's quantization, from its files, its tags, its id, or else the type of most of its weights.

        :param data: The model, as ``/api/models`` returns it.
        :param files: The names of its files.
        :returns: The quantization, or ``none`` if it is unknown.
        """
        tags = [str(t).lower() for t in data.get("tags", []) or []]
        if "gguf" in tags or any(f.lower().endswith(".gguf") for f in files):
            return SAMLLMHostQuantization.GGUF.value
        for quantization in ("awq", "gptq", "fp8", "mxfp4"):
            if quantization in tags or quantization in data.get("id", "").lower():
                return quantization
        safetensors = data.get("safetensors") or {}
        parameters: dict[str, int] = safetensors.get("parameters") or {}
        if parameters:
            dtype = max(parameters, key=parameters.__getitem__).lower()
            return {"bf16": "bf16", "f16": "fp16", "fp16": "fp16", "f32": "fp32"}.get(dtype, "none")
        return SAMLLMHostQuantization.NONE.value

    def to_info(self, data: SmarterDictType) -> ModelInfo:
        """
        Convert a model's details from the Hub's REST API to a :class:`ModelInfo`.

        The license comes from the model card, else from a ``license:`` tag.

        :param data: A model, as ``/api/models`` returns it.
        :returns: The model. Its ``files`` lists only its GGUF and safetensors files.
        """
        siblings = data.get("siblings", []) or []
        files = [s.get("rfilename", "") for s in siblings]
        card = data.get("cardData") or {}
        config = data.get("config") or {}
        raw_tags = data.get("tags", []) or []
        tags = [str(t) for t in raw_tags]
        license_ = card.get("license")
        if not license_:
            license_ = None
            for tag in tags:
                if tag.startswith("license:"):
                    license_ = tag.split(":", 1)[1]
                    break
        safetensors = data.get("safetensors") or {}
        parameter_count = safetensors.get("total")
        weight_files = [f for f in files if f.lower().endswith((".gguf", ".safetensors"))]
        return ModelInfo(
            catalog=self.name,
            source=SAMLLMHostModelSource.HUGGINGFACE.value,
            repository=data.get("id") or data.get("modelId", ""),
            task=self._task(data.get("pipeline_tag")),
            license=license_,
            gated=bool(data.get("gated")),
            architecture=config.get("model_type"),
            parameter_count=parameter_count,
            quantization=self._quantization(data, files),
            downloads=data.get("downloads"),
            likes=data.get("likes"),
            tags=tags,
            files=weight_files,
        )

    def search(self, query: Optional[str] = None, task: Optional[str] = None, limit: int = 20) -> list[ModelInfo]:
        """
        Search the Hub's models, most downloaded first.

        :param query: Text to search model ids for. Optional.
        :param task: A :class:`~smarter.apps.backoffice.llmhost.manifest.enum.SAMLLMHostTask` value, mapped to
            the Hub's pipeline tag. Optional.
        :param limit: The most models to return.
        :returns: The matching models.
        :raises LLMHostDiscoveryError: if the Hub is unavailable, or rejects the request.
        """
        params: list[tuple[str, Any]] = [("sort", "downloads"), ("direction", "-1"), ("limit", limit)]
        if query:
            params.append(("search", query))
        if task:
            params.append(("pipeline_tag", HF_TASKS.get(task, task)))
        data = self._get("/api/models", params=params)
        return [self.to_info(item) for item in data if isinstance(item, dict)]

    def get(self, repository: str) -> ModelInfo:
        """
        Return one of the Hub's models, with its context window read from its config.json.

        :param repository: The model's repository id, e.g. ``Qwen/Qwen3-8B``.
        :returns: The model.
        :raises LLMHostDiscoveryError: if ``repository`` is not a repository id, the Hub does not
            have it, denies access to it, or is unavailable.
        """
        if not re.match(r"^[\w.-]+/[\w.-]+$", repository):
            raise LLMHostDiscoveryError(f"{repository} is not a Hugging Face repository id, e.g. Qwen/Qwen3-8B.")
        data = self._get(f"/api/models/{quote(repository)}")
        if not isinstance(data, dict):
            raise LLMHostDiscoveryError(f"Hugging Face returned an unexpected response for {repository}.")
        info = self.to_info(data)
        info.context_window = self.context_window(repository)
        return info

    def context_window(self, repository: str, revision: str = "main") -> Optional[int]:
        """
        Return the model's context window, from its config.json, if it is readable.

        A multimodal model's ``text_config`` is read in place of the top-level config.

        :param repository: The model's repository id, e.g. ``Qwen/Qwen3-8B``.
        :param revision: The git revision to read config.json from.
        :returns: The context window, in tokens, or None if config.json is unreadable or names none.
        """
        try:
            config = self._get(f"/{quote(repository)}/resolve/{quote(revision)}/config.json")
        except (LLMHostDiscoveryError, ValueError):
            return None
        config = config.get("text_config", config) if isinstance(config, dict) else {}
        for key in ("max_position_embeddings", "n_positions", "max_seq_len", "seq_length"):
            if isinstance(config.get(key), int):
                return config[key]
        return None


CATALOGS: dict[str, type[ModelCatalog]] = {
    BuiltinCatalog.name: BuiltinCatalog,
    HuggingFaceCatalog.name: HuggingFaceCatalog,
}
"""The model catalogs, by the name with which a request chooses one."""


def get_catalog(name: str, **kwargs) -> ModelCatalog:
    """
    Return a new instance of a model catalog.

    :param name: The catalog's name, e.g. ``huggingface`` or ``builtin``.
    :param kwargs: The arguments of the catalog's class.
    :returns: The catalog.
    :raises LLMHostDiscoveryError: If there is no such catalog.
    """
    try:
        return CATALOGS[name](**kwargs)
    except KeyError as e:
        raise LLMHostDiscoveryError(f"{name} is not a model catalog. Use one of: {sorted(CATALOGS)}.") from e


# --- sizing ---------------------------------------------------------------------------


def weights_gb(
    parameter_count: Optional[int], quantization: str = SAMLLMHostQuantization.NONE.value
) -> Optional[float]:
    """
    Return the size of a model's weights, at the quantization's bytes per parameter, or None if unknown.

    :param parameter_count: The model's parameters, or None if unknown.
    :param quantization: The model's quantization, e.g. bf16.
    :returns: Gigabytes, or None if the parameter count is unknown.
    """
    if not parameter_count:
        return None
    return parameter_count * SAMLLMHostQuantization.bytes_per_parameter(quantization) / 1e9


def estimate_vram_gb(
    parameter_count: Optional[int], quantization: str = SAMLLMHostQuantization.NONE.value, overhead: float = 1.25
) -> Optional[int]:
    """
    Estimate the GPU memory that serving a model requires.

    It is the weights, at the quantization's bytes per parameter, plus ``overhead`` for the KV cache, activations and
    the CUDA context. It is a starting point, not a guarantee: long contexts and many concurrent requests need more.

    .. code-block:: python

        estimate_vram_gb(8_000_000_000, "bf16")  # 20

    :param parameter_count: The model's parameters, or None if unknown.
    :param quantization: The model's quantization, e.g. ``bf16``.
    :param overhead: The factor by which the size of the weights is multiplied.
    :returns: Gigabytes, rounded up, or None if the parameter count is unknown.
    """
    size = weights_gb(parameter_count, quantization)
    if size is None:
        return None
    return max(1, math.ceil(size * overhead))


def pod_cpu(gpu_count: int) -> str:
    """
    Return the CPU that an inference server's pod requests.

    It is two cores, plus two per GPU. A pod without a GPU requests three, which fit a node with 4 vCPUs after the
    kubelet's and the DaemonSets' share.

    :param gpu_count: The number of GPUs that the pod requests.
    :returns: The CPU, as a Kubernetes quantity.
    """
    return str(2 + 2 * gpu_count) if gpu_count else "3"


def pod_memory(size_gb: Optional[float], gpu_count: int) -> str:
    """
    Return the memory that an inference server's pod requests.

    The server reads the weights through host memory as it loads them, so the pod requests their size plus headroom for
    the server itself, which on CPU also holds the KV cache.

    :param size_gb: The size of the weights, in gigabytes, or None if unknown.
    :param gpu_count: The number of GPUs that the pod requests.
    :returns: The memory, as a Kubernetes quantity: at least 8Gi with a GPU, or 2Gi without.
    """
    size_gb = size_gb or 0
    if gpu_count:
        return f"{max(8, math.ceil(size_gb * 1.2) + 4)}Gi"
    return f"{max(2, math.ceil(size_gb * 1.2) + 2)}Gi"


def gpus_for(vram_gb: int, compute: LLMHostCompute) -> Optional[int]:
    """
    Return the fewest of the compute's GPUs that fit ``vram_gb``, in powers of two for tensor parallelism, or None.

    :param vram_gb: The GPU memory that the model requires, in gigabytes.
    :param compute: The LLMHostCompute whose nodes would serve the model.
    :returns: The GPU count, or None if the compute has no GPUs, or too few to fit the model.
    """
    if not compute.has_gpu:
        return None
    count = 1
    while count * compute.gpu_memory_gb < vram_gb:
        count *= 2
    if count > compute.gpu_count:
        return None
    return count


def recommend_resources(
    parameter_count: Optional[int],
    quantization: str = SAMLLMHostQuantization.NONE.value,
    cpu_ok: bool = False,
    computes: Optional[Iterable[LLMHostCompute]] = None,
) -> SmarterDictType:
    """
    Recommend the compute, and the spec.resources of one replica's pod, for a model.

    The pod requests what the model needs: the fewest GPUs that fit its GPU memory, and the CPU
    and memory that its inference server needs. The compute is the cheapest whose node fits
    the pod: see :func:`~smarter.apps.backoffice.llmhost.services.compute.choose_compute`.

    :param parameter_count: The model's parameters.
    :param quantization: The model's quantization, e.g. bf16.
    :param cpu_ok: Whether the engine can run on CPU, e.g. llama_cpp and ollama. Small models then
        run without a GPU.
    :param computes: The computes to choose from. Defaults to the built-in LLMHostComputes.
    :returns: spec.resources fields, plus spec.compute, under ``compute``, and
        engine.tensorParallelSize, under ``tensorParallelSize``. Empty if the size is unknown.
    :raises LLMHostDiscoveryError: if no compute fits the model.
    """
    vram_gb = estimate_vram_gb(parameter_count, quantization)
    if vram_gb is None:
        return {}
    computes = list(computes if computes is not None else builtin_computes())
    size_gb = weights_gb(parameter_count, quantization)
    options: list[tuple[SmarterDictType, PodRequests]] = []
    if cpu_ok and vram_gb <= 4:
        cpu = pod_cpu(0)
        memory = pod_memory(size_gb, 0)
        resources: SmarterDictType = {"gpuCount": 0, "cpu": cpu, "memory": memory}
        options.append((resources, PodRequests(cpu_millicores(cpu), memory_mib(memory))))
    # then the fewest GPUs that fit, of any compute.
    gpu_counts = set()
    for compute in computes:
        gpu_count = gpus_for(vram_gb, compute)
        if gpu_count:
            gpu_counts.add(gpu_count)
    for count in sorted(gpu_counts):
        cpu = pod_cpu(count)
        memory = pod_memory(size_gb, count)
        resources = {
            "gpuCount": count,
            "vramRequiredGb": vram_gb,
            "cpu": cpu,
            "memory": memory,
        }
        pod = PodRequests(cpu_millicores(cpu), memory_mib(memory), count, vram_gb)
        options.append((resources, pod))
    for resources, pod in options:
        try:
            compute = choose_compute(pod, computes)
        except LLMHostComputeError:
            continue
        count = resources["gpuCount"]
        return {**resources, "compute": compute.name, "tensorParallelSize": count if count > 1 else None}
    raise LLMHostDiscoveryError(
        f"The model requires about {vram_gb} GB of GPU memory, which no LLMHostCompute's node provides. "
        "Use a quantized variant, or add an LLMHostCompute with more GPU memory."
    )


def default_engine(info: ModelInfo) -> str:
    """
    Return the engine that best serves a model.

    :param info: The model, from a catalog.
    :returns: ollama for a model of the Ollama library, tei for embeddings, llama_cpp for GGUF, else vllm.
    """
    if info.source == SAMLLMHostModelSource.OLLAMA.value:
        return SAMLLMHostEngine.OLLAMA.value
    if info.task == SAMLLMHostTask.EMBEDDING.value:
        return SAMLLMHostEngine.TEI.value
    if info.quantization == SAMLLMHostQuantization.GGUF.value:
        return SAMLLMHostEngine.LLAMA_CPP.value
    return SAMLLMHostEngine.VLLM.value


def _choose_gguf_file(info: ModelInfo, engine: str) -> Optional[str]:
    """
    Choose the weights file that llama_cpp loads, from the model's GGUF files.

    :param info: From a catalog.
    :param engine: The engine.
    :returns: The file, or None when the engine is not llama_cpp, or the model has no GGUF file.
    :raises LLMHostDiscoveryError: when llama_cpp serves a Hugging Face model that has no GGUF file.
    """
    gguf_files = sorted(f for f in info.files if f.lower().endswith(".gguf"))
    file = None
    if engine != SAMLLMHostEngine.LLAMA_CPP.value:
        return file
    # prefer the popular Q4_K_M quantization, else the first file.
    for gguf_file in gguf_files:
        if "q4_k_m" in gguf_file.lower():
            file = gguf_file
            break
    if file is None and gguf_files:
        file = gguf_files[0]
    if file is None and info.source == SAMLLMHostModelSource.HUGGINGFACE.value:
        raise LLMHostDiscoveryError(f"{info.repository} has no GGUF file, which llama_cpp requires.")
    return file


def draft_manifest(
    info: ModelInfo,
    engine: Optional[str] = None,
    name: Optional[str] = None,
    token_secret: Optional[str] = None,
    computes: Optional[Iterable[LLMHostCompute]] = None,
) -> SmarterDictType:
    """
    Draft an LLMHost manifest for a model.

    Built-in models return their own manifest, unless an engine or a name is given. For others, the manifest is sized by
    :func:`recommend_resources`. Review it, especially ``resources`` and ``engine.args``, before applying it.

    :param info: The model, from a catalog.
    :param engine: The engine. Defaults to :func:`default_engine`.
    :param name: The LLMHost's name. Defaults to the repository's name.
    :param token_secret: The name of a Smarter Secret with a Hugging Face token. It is used only for a gated model.
    :param computes: The computes to choose from. Defaults to the built-in LLMHostComputes.
    :returns: The manifest.
    :raises LLMHostDiscoveryError: If no compute fits the model, or llama_cpp is to serve a model without a GGUF file.
    """
    if info.manifest and engine is None and name is None:
        return info.manifest
    engine = engine or default_engine(info)
    repository_name = info.repository.split("/")[-1]
    name = name or dns_label(repository_name).replace("-", "_")[:50].strip("_")
    file = _choose_gguf_file(info, engine)

    cpu_ok = engine in (SAMLLMHostEngine.LLAMA_CPP.value, SAMLLMHostEngine.OLLAMA.value, SAMLLMHostEngine.TEI.value)
    resources = recommend_resources(info.parameter_count, info.quantization, cpu_ok=cpu_ok, computes=computes)
    tensor_parallel_size = resources.pop("tensorParallelSize", None)
    compute = resources.pop("compute", None)
    if not resources and engine in (SAMLLMHostEngine.VLLM.value, SAMLLMHostEngine.SGLANG.value):
        resources = {"gpuCount": 1}

    model: SmarterDictType = {
        "source": info.source,
        "repository": info.repository,
        "task": info.task,
        "quantization": info.quantization,
    }
    if info.source == SAMLLMHostModelSource.HUGGINGFACE.value:
        model["revision"] = "main"
    optional = {
        "file": file,
        "tokenSecret": token_secret if info.gated else None,
        "license": info.license,
        "architecture": info.architecture,
        "parameterCount": info.parameter_count,
        "contextWindow": info.context_window,
    }
    model.update({key: value for key, value in optional.items() if value is not None})
    engine_config: SmarterDictType = {"name": engine}
    if tensor_parallel_size:
        engine_config["tensorParallelSize"] = tensor_parallel_size
    if info.context_window and engine == SAMLLMHostEngine.VLLM.value and info.context_window > 32768:
        # a long context's KV cache rarely fits by default; raise it deliberately.
        engine_config["contextLength"] = 32768

    return {
        "apiVersion": "smarter.sh/v1",
        "kind": SmarterJournalThings.LLMHOST.value,
        "metadata": {
            "name": name,
            "description": info.description or f"{info.repository}, served by {engine}.",
            "version": "1.0.0",
            "tags": [info.task, engine],
            "annotations": [{"smarter.sh/llmhost/catalog": info.catalog}],
        },
        "spec": {
            "model": model,
            "engine": engine_config,
            **({"compute": compute} if compute else {}),
            "resources": resources,
        },
    }


__all__ = [
    "BuiltinCatalog",
    "CATALOGS",
    "HuggingFaceCatalog",
    "ModelCatalog",
    "ModelInfo",
    "default_engine",
    "draft_manifest",
    "estimate_vram_gb",
    "get_catalog",
    "gpus_for",
    "pod_cpu",
    "pod_memory",
    "recommend_resources",
    "weights_gb",
]
