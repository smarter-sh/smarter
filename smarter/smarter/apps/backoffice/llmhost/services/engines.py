# pylint: disable=unused-argument
"""
The inference engines, i.e. the servers that load an LLMHost's weights and expose an API.

Each :class:`Engine` translates the engine-neutral ``spec.engine`` settings, e.g. ``contextLength``, and a
:class:`~smarter.apps.backoffice.llmhost.services.sources.ResolvedModel`, into its own container: image, command,
arguments, environment and probes. ``spec.engine.args`` and ``spec.engine.env`` are appended as they are, for everything
else.

Secrets are never written into arguments. The renderer injects them as environment variables from the LLMHost's
Kubernetes Secret: ``HF_TOKEN``, and the API key, as :attr:`Engine.api_key_env`. Engines that read the API key from an
argument refer to the variable with Kubernetes' ``$(VAR)`` expansion.
"""

import posixpath
from typing import Any, Optional

from smarter.apps.backoffice.llmhost.const import (
    CONTAINER_BIND_ADDRESS,
    DEFAULT_CPU_IMAGES,
    DEFAULT_IMAGES,
    MODELS_MOUNT_PATH,
)
from smarter.apps.backoffice.llmhost.manifest.enum import (
    SAMLLMHostEngine,
    SAMLLMHostModelSource,
)
from smarter.apps.backoffice.llmhost.manifest.models.llmhost.spec import (
    SAMLLMHostSpec,
    engine_supports_api_key,
)
from smarter.lib.typing import SmarterDictType

from .exceptions import LLMHostConfigurationError
from .sources import ResolvedModel

API_KEY_ENV = "SMARTER_API_KEY"
"""The environment variable with the API key, for engines that take it as an argument."""
HF_HOME = posixpath.join(MODELS_MOUNT_PATH, "huggingface")
"""The Hugging Face libraries' folder, on the model volume, so that weights are downloaded once."""


class Engine:
    """
    An inference server.

    Subclasses set the class attributes, and override :meth:`model_args` and
    :meth:`setting_args`, which translate the model and the common settings into arguments.
    """

    name: str = ""
    port: int = 8000
    health_path: str = "/health"
    openai_path: str = "/v1"
    api_key_env: Optional[str] = None
    """The environment variable that the engine reads its API key from."""

    def image(self, spec: SAMLLMHostSpec) -> str:
        """
        Return the container image.

        :param spec: The LLMHost's spec.
        :returns: ``spec.engine.image``, else the engine's official image, for CPU nodes if the spec requests no GPU and
            there is one.
        """
        if spec.engine.image:
            return spec.engine.image
        if not spec.resources.gpuCount and self.name in DEFAULT_CPU_IMAGES:
            return DEFAULT_CPU_IMAGES[self.name]
        return DEFAULT_IMAGES[self.name]

    def container_port(self, spec: SAMLLMHostSpec) -> int:
        """
        Return the port that the server listens on: spec.engine.port, else the engine's default.

        :param spec: The LLMHost's spec.
        :returns: The port.
        """
        return spec.engine.port or self.port

    def served_name(self, spec: SAMLLMHostSpec, default: str) -> str:
        """
        Return the model name that clients send in their requests.

        :param spec: The LLMHost's spec.
        :param default: The name to use when spec.model.servedName is not set.
        :returns: spec.model.servedName, else ``default``.
        """
        return spec.model.servedName or default

    def command(self, spec: SAMLLMHostSpec, model: ResolvedModel) -> Optional[list[str]]:
        """
        Return the command that overrides the image's entrypoint, if not None.

        :param spec: The LLMHost's spec.
        :param model: The resolved model.
        :returns: spec.engine.command, which only the custom engine permits.
        """
        return spec.engine.command

    def model_args(self, spec: SAMLLMHostSpec, model: ResolvedModel, served_name: str) -> list[str]:
        """
        Return the arguments that tell the engine which model to load.

        :param spec: The LLMHost's spec.
        :param model: The resolved model.
        :param served_name: The model name that clients send.
        :returns: The arguments: an empty list, unless the engine overrides it.
        """
        return []

    def setting_args(self, spec: SAMLLMHostSpec) -> list[str]:
        """
        Return the arguments of the common settings, e.g. ``contextLength``.

        :param spec: The LLMHost's spec.
        :returns: The arguments: an empty list, unless the engine overrides it.
        """
        return []

    def api_key_args(self) -> list[str]:
        """
        Return the arguments that pass the API key, for engines that do not read it from the environment.

        :returns: The arguments: an empty list, unless the engine overrides it.
        """
        return []

    def args(self, spec: SAMLLMHostSpec, model: ResolvedModel, served_name: str, api_key: bool) -> list[str]:
        """
        Return all the engine's arguments: the model's, the settings', the API key's, then spec.engine.args.

        :param spec: The LLMHost's spec.
        :param model: The resolved model.
        :param served_name: The model name that clients send.
        :param api_key: Whether the server authenticates requests with an API key.
        :returns: The arguments.
        """
        model_args = self.model_args(spec, model, served_name)
        setting_args = self.setting_args(spec)
        args = [*model_args, *setting_args]
        if api_key:
            args += self.api_key_args()
        all_args = args + list(spec.engine.args)
        return all_args

    def env(self, spec: SAMLLMHostSpec, model: ResolvedModel) -> dict[str, str]:
        """
        Return the environment variables, other than secrets.

        The variables of ``spec.engine.env`` override the engine's own.

        :param spec: The LLMHost's spec.
        :param model: The resolved model.
        :returns: The variables, by name.
        """
        hub_cache = posixpath.join(HF_HOME, "hub")
        env = {"HF_HOME": HF_HOME, "HF_HUB_CACHE": hub_cache, **spec.engine.env}
        return env

    def probe(self, spec: SAMLLMHostSpec) -> SmarterDictType:
        """
        Return the handler of the startup and readiness probes.

        :param spec: The LLMHost's spec.
        :returns: The handler: a GET request of the health path, unless the engine overrides it.
        """
        return {"httpGet": {"path": self.health_path_for(spec), "port": "http"}}

    def health_path_for(self, spec: SAMLLMHostSpec) -> str:
        """
        Return the HTTP health path: spec.healthCheck.path, else the engine's.

        :param spec: The LLMHost's spec.
        :returns: The path.
        """
        return spec.healthCheck.path or self.health_path

    def supports_api_key(self) -> bool:
        """
        Return whether the engine authenticates requests with an API key.

        :returns: True if it does.
        """
        return engine_supports_api_key(self.name)


def flag(args: list[str], name: str, value: Any) -> None:
    """
    Append ``name value`` to args, if value is set: neither None nor False.

    :param args: The arguments, changed in place.
    :param name: The flag, e.g. ``--dtype``.
    :param value: The flag's value, converted to a string.
    """
    if value is not None and value is not False:
        args += [name, str(value)]


class VllmEngine(Engine):
    """
    The vLLM engine: high-throughput serving on GPUs, with an OpenAI-compatible api.

    It reads its API key from the environment.
    """

    name = SAMLLMHostEngine.VLLM.value
    api_key_env = "VLLM_API_KEY"

    def model_args(self, spec, model, served_name):
        """
        Return the model, served name, bind address and port, and revision of a remote model, as vLLM's flags.

        :param spec: The LLMHost's spec.
        :param model: The resolved model.
        :param served_name: The model name that clients send.
        :returns: The arguments.
        """
        location = model.path if model.local else model.reference
        args = ["--model", location, "--served-model-name", served_name]
        args += ["--host", CONTAINER_BIND_ADDRESS, "--port", str(self.container_port(spec))]
        if not model.local:
            flag(args, "--revision", model.revision)
        return args

    def setting_args(self, spec):
        """
        Return the common settings, except the port, as vLLM's flags.

        :param spec: The LLMHost's spec.
        :returns: The arguments.
        """
        args: list[str] = []
        engine = spec.engine
        flag(args, "--max-model-len", engine.contextLength)
        flag(args, "--tensor-parallel-size", engine.tensorParallelSize)
        flag(args, "--gpu-memory-utilization", engine.gpuMemoryUtilization)
        flag(args, "--dtype", engine.dtype)
        flag(args, "--max-num-seqs", engine.maxConcurrentRequests)
        if engine.trustRemoteCode:
            args.append("--trust-remote-code")
        return args


class TgiEngine(Engine):
    """
    The engine of Hugging Face's Text Generation Inference.

    It has no API key, so a public Ingress needs ``network.allowUnauthenticated``.
    """

    name = SAMLLMHostEngine.TGI.value
    port = 80

    def model_args(self, spec, model, served_name):
        """
        Return the model id, bind address and port, and revision of a remote model, as TGI's flags.

        TGI has no served name.

        :param spec: The LLMHost's spec.
        :param model: The resolved model.
        :param served_name: The model name that clients send.
        :returns: The arguments.
        """
        location = model.path if model.local else model.reference
        args = ["--model-id", location]
        args += ["--hostname", CONTAINER_BIND_ADDRESS, "--port", str(self.container_port(spec))]
        if not model.local:
            flag(args, "--revision", model.revision)
        return args

    def setting_args(self, spec):
        """
        Return the context length, sharding, dtype, concurrency and trustRemoteCode, as TGI's flags.

        :param spec: The LLMHost's spec.
        :returns: The arguments.
        """
        args: list[str] = []
        engine = spec.engine
        flag(args, "--max-total-tokens", engine.contextLength)
        if engine.contextLength:
            # TGI requires the input to leave room for at least one generated token.
            flag(args, "--max-input-tokens", engine.contextLength - 1)
        flag(args, "--num-shard", engine.tensorParallelSize)
        flag(args, "--dtype", engine.dtype)
        flag(args, "--max-concurrent-requests", engine.maxConcurrentRequests)
        if engine.trustRemoteCode:
            args.append("--trust-remote-code")
        return args


class SglangEngine(Engine):
    """
    The SGLang engine.

    It takes its API key as an argument, which refers to an environment variable.
    """

    name = SAMLLMHostEngine.SGLANG.value
    port = 30000
    api_key_env = API_KEY_ENV

    def command(self, spec, model):
        """
        Run SGLang's server module, which the image does not use as its entrypoint.

        :param spec: The LLMHost's spec.
        :param model: The resolved model.
        :returns: The command.
        """
        return ["python3", "-m", "sglang.launch_server"]

    def model_args(self, spec, model, served_name):
        """
        Return the model path, served name, bind address and port, and revision of a remote model, as SGLang's flags.

        :param spec: The LLMHost's spec.
        :param model: The resolved model.
        :param served_name: The model name that clients send.
        :returns: The arguments.
        """
        location = model.path if model.local else model.reference
        args = ["--model-path", location, "--served-model-name", served_name]
        args += ["--host", CONTAINER_BIND_ADDRESS, "--port", str(self.container_port(spec))]
        if not model.local:
            flag(args, "--revision", model.revision)
        return args

    def setting_args(self, spec):
        """
        Return the common settings, except the port, as SGLang's flags.

        :param spec: The LLMHost's spec.
        :returns: The arguments.
        """
        args: list[str] = []
        engine = spec.engine
        flag(args, "--context-length", engine.contextLength)
        flag(args, "--tp", engine.tensorParallelSize)
        flag(args, "--mem-fraction-static", engine.gpuMemoryUtilization)
        flag(args, "--dtype", engine.dtype)
        flag(args, "--max-running-requests", engine.maxConcurrentRequests)
        if engine.trustRemoteCode:
            args.append("--trust-remote-code")
        return args

    def api_key_args(self):
        """Pass the API key with ``--api-key``, from the environment variable that holds it."""
        return ["--api-key", f"$({API_KEY_ENV})"]


class LlamaCppEngine(Engine):
    """
    The engine of llama.cpp's llama-server, for GGUF models, on CPU or GPU.

    It loads a single weights file, from the model volume or from the Hugging Face Hub.
    """

    name = SAMLLMHostEngine.LLAMA_CPP.value
    port = 8080
    api_key_env = "LLAMA_API_KEY"

    def model_args(self, spec, model, served_name):
        """
        Return where llama-server loads the GGUF file from, its alias, and the bind address and port, as flags.

        :param spec: The LLMHost's spec.
        :param model: The resolved model.
        :param served_name: The model name that clients send.
        :returns: The arguments.
        """
        if model.local:
            args = ["--model", model.path]
        else:
            args = ["--hf-repo", model.reference, "--hf-file", str(model.file)]
        args += ["--alias", served_name, "--host", CONTAINER_BIND_ADDRESS, "--port", str(self.container_port(spec))]
        if spec.model.task == "embedding":
            args.append("--embedding")
        return args

    def setting_args(self, spec):
        """
        Return the context size, the parallelism, and the offload of layers to a GPU, as llama-server's flags.

        :param spec: The LLMHost's spec.
        :returns: The arguments.
        """
        args: list[str] = []
        engine = spec.engine
        flag(args, "--ctx-size", engine.contextLength)
        flag(args, "--parallel", engine.maxConcurrentRequests)
        if spec.resources.gpuCount:
            args += ["--n-gpu-layers", "999"]
        return args

    def env(self, spec, model):
        """
        Return the base environment, plus ``LLAMA_CACHE`` on the model volume, where llama-server downloads models.

        :param spec: The LLMHost's spec.
        :param model: The resolved model.
        :returns: The variables.
        """
        llama_cache = posixpath.join(MODELS_MOUNT_PATH, "llama.cpp")
        base_env = super().env(spec, model)
        env = {"LLAMA_CACHE": llama_cache, **base_env}
        return env


class OllamaEngine(Engine):
    """
    Ollama, for GGUF models, on CPU or GPU.

    The container starts ``ollama serve``, then pulls the model. The probes run
    ``ollama show``, so that a replica is ready only when the model is pulled.
    """

    name = SAMLLMHostEngine.OLLAMA.value
    port = 11434
    health_path = "/"
    MODEL_ENV = "SMARTER_OLLAMA_MODEL"
    """The environment variable with the model's Ollama tag, which the container's shell command and its probes read."""

    @staticmethod
    def tag(model: ResolvedModel) -> str:
        """
        Return the Ollama tag.

        Hugging Face GGUF repositories are pulled as hf.co/<repository>[:<quantization>].

        :param model: The resolved model.
        :returns: The tag.
        """
        if model.source == SAMLLMHostModelSource.HUGGINGFACE.value:
            tag = f"hf.co/{model.reference}"
            if model.file:
                tag += f":{model.file}"
            return tag
        return model.reference

    def served_name(self, spec, default):
        """
        Return the model's Ollama tag, by which Ollama names models.

        :param spec: The LLMHost's spec.
        :param default: Unused.
        :returns: The tag.
        """
        # ollama names models by their tag.
        model = ResolvedModel(source=spec.model.source, reference=spec.model.repository, file=spec.model.file)
        return self.tag(model)

    def command(self, spec, model):
        """
        Start ``ollama serve``, wait until it answers, then pull the model.

        :param spec: The LLMHost's spec.
        :param model: The resolved model.
        :returns: A shell command.
        """
        script = (
            "ollama serve & pid=$!; until ollama list >/dev/null 2>&1; do sleep 1; done; "
            f'ollama pull "${self.MODEL_ENV}" && wait $pid'
        )
        return ["/bin/sh", "-c", script]

    def env(self, spec, model):
        """
        Return Ollama's environment: its address, its models folder, the model's tag, and the common settings.

        :param spec: The LLMHost's spec.
        :param model: The resolved model.
        :returns: The variables, overridden by spec.engine.env.
        """
        env = {
            "OLLAMA_HOST": f"0.0.0.0:{self.container_port(spec)}",
            "OLLAMA_MODELS": posixpath.join(MODELS_MOUNT_PATH, "ollama"),
            "OLLAMA_KEEP_ALIVE": "-1",
            self.MODEL_ENV: self.tag(model),
        }
        if spec.engine.contextLength:
            env["OLLAMA_CONTEXT_LENGTH"] = str(spec.engine.contextLength)
        if spec.engine.maxConcurrentRequests:
            env["OLLAMA_NUM_PARALLEL"] = str(spec.engine.maxConcurrentRequests)
        return {**env, **spec.engine.env}

    def probe(self, spec):
        """
        Run ``ollama show`` on the model, so that a replica is ready only when the model is pulled.

        :param spec: The LLMHost's spec.
        :returns: The probe's exec handler.
        """
        return {"exec": {"command": ["/bin/sh", "-c", f'ollama show "${self.MODEL_ENV}" >/dev/null']}}


class TeiEngine(Engine):
    """
    The engine of Hugging Face's Text Embeddings Inference, for embedding models, on CPU or GPU.

    It reads its API key from the environment.
    """

    name = SAMLLMHostEngine.TEI.value
    port = 80
    api_key_env = "API_KEY"

    def model_args(self, spec, model, served_name):
        """
        Return the model id, bind address and port, and revision of a remote model, as TEI's flags.

        TEI has no served name.

        :param spec: The LLMHost's spec.
        :param model: The resolved model.
        :param served_name: The model name that clients send.
        :returns: The arguments.
        """
        location = model.path if model.local else model.reference
        args = ["--model-id", location]
        args += ["--hostname", CONTAINER_BIND_ADDRESS, "--port", str(self.container_port(spec))]
        if not model.local:
            flag(args, "--revision", model.revision)
        return args

    def setting_args(self, spec):
        """
        Return the concurrency and dtype, as TEI's flags.

        :param spec: The LLMHost's spec.
        :returns: The arguments.
        """
        args: list[str] = []
        flag(args, "--max-concurrent-requests", spec.engine.maxConcurrentRequests)
        flag(args, "--dtype", spec.engine.dtype)
        return args


class CustomEngine(Engine):
    """
    Any other image.

    Only spec.engine.command, args and env are used.
    """

    name = SAMLLMHostEngine.CUSTOM.value

    def image(self, spec):
        """
        Return the container image: spec.engine.image, which is required.

        :param spec: The LLMHost's spec.
        :returns: The image.
        :raises LLMHostConfigurationError: if spec.engine.image is not set.
        """
        if not spec.engine.image:
            raise LLMHostConfigurationError("engine.image: is required when engine.name is custom.")
        return spec.engine.image


ENGINES: dict[str, Engine] = {
    engine.name: engine
    for engine in (
        VllmEngine(),
        TgiEngine(),
        SglangEngine(),
        LlamaCppEngine(),
        OllamaEngine(),
        TeiEngine(),
        CustomEngine(),
    )
}
"""The one instance of each engine, by its name in the manifest."""


def get_engine(name: str) -> Engine:
    """
    Return the engine of a name.

    :param name: The name, a :class:`~smarter.apps.backoffice.llmhost.manifest.enum.SAMLLMHostEngine` value.
    :returns: The engine.
    :raises LLMHostConfigurationError: If it is not supported.
    """
    try:
        return ENGINES[name]
    except KeyError as e:
        raise LLMHostConfigurationError(f"engine.name: {name} is not supported.") from e


__all__ = ["API_KEY_ENV", "ENGINES", "Engine", "get_engine"]
