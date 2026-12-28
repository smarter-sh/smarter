"""
What an Extension's tools are, found without importing its code into the app.

An Extension is a third party's Python code, and importing it runs it. The app holds the platform's credentials, so it
never imports an Extension that isn't Official. Instead, :func:`inspect_extension` sends an
:class:`ExtensionInspectionCall` through the tool runner (:mod:`smarter.apps.backoffice.llmtool.runner`) to the
Extension worker, which has no database and none of the platform's credentials (ADR-038). The worker imports the code in
a process that is discarded afterwards, and returns each tool's name, description, parameters and cache time.

The answer comes from the Extension's own code, so :class:`ExtensionToolSpec` and :func:`parse_tool_specs` check it. It
is saved with the installed version (:attr:`~smarter.apps.backoffice.llmtool.models.ExtensionVersion.tool_specs`), and
:func:`tool_specs_for` reads it from there.

Without the tool worker there is no sandbox, and only Official Extensions, which the Smarter team writes, run:
:func:`sandbox_problem`.
"""

from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeoutError
from typing import TYPE_CHECKING, Final, Literal, Optional

from cache_results import lazy_cache
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    TypeAdapter,
    ValidationError,
)

from smarter.apps.backoffice.llmtool.runner import (
    ToolCall,
    ToolCallResult,
    get_tool_runner,
)
from smarter.common.conf import smarter_settings
from smarter.lib import json, logging
from smarter.lib.django.connections import close_thread_connections
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .exceptions import SmarterExtensionLoadError
from .loader import load_by_key, publish_archive, publish_archive_bytes
from .manifest import ExtensionManifest, describe_validation_errors
from .protocol import MAX_DESCRIPTION_LENGTH, TOOL_NAME_PATTERN

if TYPE_CHECKING:
    from smarter.apps.backoffice.llmtool.models import ExtensionVersion

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.EXTENSION_LOGGING])

EXTENSION_INSPECTION_KIND: Final = "extension_inspection"
"""The ``kind`` of an inspection, which selects :func:`execute_inspection_call`."""

INSPECTION_TIMEOUT_SECONDS = 15.0
"""Seconds that an Extension's code may take to import."""

MAX_TOOL_SPECS_LENGTH = 256 * 1024
"""The most characters of JSON that an Extension's tools may take together."""

OFFICIAL_TRUST_BADGE = "official"
"""The trust badge of the Extensions that the Smarter team writes.

It is :attr:`smarter.apps.backoffice.llmtool.models.ExtensionTrustBadge.OFFICIAL`, whose module imports this package.
"""

FAILURE_CACHE_KEY_PREFIX = "smarter:extension:inspection_failure:"
"""The cache key of why an archive's last inspection failed, followed by the archive's sha256."""

FAILURE_CACHE_SECONDS = 60
"""Seconds before :func:`tool_specs_for` inspects a version again that failed, so that no prompt waits for each retry."""


class ExtensionToolSpec(BaseModel):
    """
    What the app knows of one of an Extension's tools: plain values, which its code returned in the Extension worker.

    :ivar name: The tool's own name, e.g. ``get_weather``.
    :ivar description: Its description for the LLM.
    :ivar parameters: The JSON schema of its arguments.
    :ivar cache_ttl: Seconds that its results may be cached, or 0.
    :ivar requires_end_user: Whether it is offered only in authenticated chat sessions.
    """

    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., pattern=TOOL_NAME_PATTERN.pattern)
    description: str = Field(..., min_length=1, max_length=MAX_DESCRIPTION_LENGTH)
    parameters: dict[str, JsonValue]
    cache_ttl: int = Field(0, ge=0)
    requires_end_user: bool = False


TOOL_SPECS: TypeAdapter[list[ExtensionToolSpec]] = TypeAdapter(list[ExtensionToolSpec])
"""Validates, and serializes, the list of an extension's tools."""


class ExtensionInspectionCall(ToolCall):
    """
    An inspection of an Extension's code, resolved for execution.

    It carries no setting, no Secret and no caller: only which archive to import.

    :ivar slug: The Extension's slug.
    :ivar sha256: The sha256 of the archive, which the app published in the cache.
    :ivar timeout: Seconds that the import may take.
    """

    kind: Literal["extension_inspection"] = EXTENSION_INSPECTION_KIND
    slug: str
    sha256: str
    timeout: float = INSPECTION_TIMEOUT_SECONDS


def tools_are_sandboxed() -> bool:
    """
    Return whether Extensions' code runs in the Extension worker, rather than in the app.

    :returns: True if the app sends tool calls to the tool workers (``workerTools.enabled`` in the Helm chart).
    """
    sandboxed = smarter_settings.app_llmtool_tool_runner == "remote"
    return sandboxed


def sandbox_problem(trust_badge: str) -> Optional[str]:
    """
    Explain why an Extension may not run on this platform, if it may not: it isn't Official, and there is no sandbox.

    :param trust_badge: The Extension's trust badge.
    :returns: The explanation, or None if it may run.
    """
    if trust_badge == OFFICIAL_TRUST_BADGE:
        return None
    if tools_are_sandboxed():
        return None
    return (
        "this platform has no sandbox to run it in. Only Official Smarter Extensions run without the tool worker, "
        "which workerTools.enabled turns on in the Helm chart"
    )


def load_tool_specs(call: ExtensionInspectionCall) -> list[JsonValue]:
    """
    Import an archive's code into this process, and describe its tools.

    :param call: The inspection.
    :returns: Each tool's :class:`ExtensionToolSpec`, as JSON, in the order of the manifest.
    :raises SmarterExtensionLoadError: If the code can't be imported, or its tools aren't valid.
    """
    try:
        loaded = load_by_key(call.slug, call.sha256)
        specs: list[JsonValue] = []
        for tool in loaded.tools.values():
            spec = ExtensionToolSpec(
                name=tool.name,
                description=tool.tool_description(),
                parameters=tool.parameters(),
                cache_ttl=tool.cache_ttl,
                requires_end_user=tool.requires_end_user,
            )
            specs.append(spec.model_dump(mode="json"))
        return specs
    finally:
        # it runs in a thread of its own, which has its own database connection where there is a database.
        close_thread_connections()


def execute_inspection_call(call: ToolCall) -> ToolCallResult:
    """
    Execute an inspection, in the Extension worker, or in the app for an Official Extension when there is no worker.

    :param call: The call, an :class:`ExtensionInspectionCall`.
    :returns: The tools' specs; or a result with a ``failure``, if the code can't be imported in time, or its tools
        aren't valid.
    :raises TypeError: If the call isn't an :class:`ExtensionInspectionCall`.
    """
    if not isinstance(call, ExtensionInspectionCall):
        raise TypeError(f"execute_inspection_call() needs an ExtensionInspectionCall, not a {type(call).__name__}.")
    executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix=f"inspect-{call.slug}")
    future = executor.submit(load_tool_specs, call)
    try:
        specs = future.result(timeout=call.timeout)
    except FutureTimeoutError:
        return ToolCallResult(failure=f"{call.slug} could not be imported within {call.timeout:g} seconds")
    except SmarterExtensionLoadError as e:
        return ToolCallResult(failure=e.message)
    # the tools' descriptions and schemas are made by the Extension's code, which can fail in any way at all.
    # pylint: disable=broad-exception-caught
    except Exception as e:
        return ToolCallResult(failure=f"{call.slug} could not describe its tools: {type(e).__name__}: {e}")
    finally:
        executor.shutdown(wait=False)
    result = ToolCallResult(value=specs)
    return result


def parse_tool_specs(slug: str, value: JsonValue, manifest: ExtensionManifest) -> list[ExtensionToolSpec]:
    """
    Check what an Extension's code said of its tools, which the app doesn't trust.

    :param slug: The Extension's slug.
    :param value: The value of an inspection's result, or a version's saved specs.
    :param manifest: The version's manifest, which declares how many tools it has.
    :returns: The tools.
    :raises SmarterExtensionLoadError: If the value isn't a valid list of the manifest's tools.
    """
    if len(json.dumps(value)) > MAX_TOOL_SPECS_LENGTH:
        raise SmarterExtensionLoadError(f"{slug}: its tools' definitions are too long")
    try:
        specs = TOOL_SPECS.validate_python(value)
    except ValidationError as e:
        problems = describe_validation_errors(e, whole_location="tools")
        raise SmarterExtensionLoadError(f"{slug}: its tools' definitions are not valid: {problems}") from e
    names = {spec.name for spec in specs}
    if len(names) != len(specs) or len(specs) != len(manifest.smarter.tools):
        raise SmarterExtensionLoadError(f"{slug}: its tools are not those that its manifest declares")
    for spec in specs:
        if spec.parameters.get("type") != "object":
            raise SmarterExtensionLoadError(f"{slug}: the parameters of {spec.name} are not an object's JSON schema")
    return specs


def run_inspection(manifest: ExtensionManifest, sha256: str, trust_badge: str) -> list[ExtensionToolSpec]:
    """
    Have the code of an archive, which is already published in the cache, imported, and return its tools.

    :param manifest: The archive's manifest.
    :param sha256: The archive's sha256.
    :param trust_badge: The Extension's trust badge.
    :returns: The tools.
    :raises SmarterExtensionLoadError: If the Extension may not run here, its code can't be imported, or its tools
        aren't valid.
    """
    problem = sandbox_problem(trust_badge)
    if problem:
        raise SmarterExtensionLoadError(f"{manifest.slug} can't run: {problem}.")
    call = ExtensionInspectionCall(slug=manifest.slug, sha256=sha256)
    result = get_tool_runner().run(call)
    if result.failure is not None:
        raise SmarterExtensionLoadError(result.failure)
    specs = parse_tool_specs(manifest.slug, result.value, manifest)
    return specs


def inspect_extension(
    manifest: ExtensionManifest, sha256: str, data: bytes, trust_badge: str
) -> list[ExtensionToolSpec]:
    """
    Return the tools of an archive that isn't installed yet.

    :param manifest: The archive's manifest.
    :param sha256: The archive's sha256.
    :param data: The archive's bytes, which are published in the cache for the Extension worker to load.
    :param trust_badge: The Extension's trust badge.
    :returns: The tools.
    :raises SmarterExtensionLoadError: As :func:`run_inspection` does.
    """
    publish_archive_bytes(sha256, data)
    specs = run_inspection(manifest, sha256, trust_badge)
    return specs


def save_tool_specs(version: "ExtensionVersion") -> list[ExtensionToolSpec]:
    """
    Inspect an installed version, and save its tools with it.

    :param version: The installed version.
    :returns: The tools.
    :raises SmarterExtensionLoadError: As :func:`run_inspection` does.
    """
    publish_archive(version)
    specs = run_inspection(version.parsed_manifest, version.sha256, version.extension.trust_badge)
    version.tool_specs = TOOL_SPECS.dump_python(specs, mode="json")
    type(version).objects.filter(pk=version.pk).update(tool_specs=version.tool_specs)
    logger.info("saved the tools of %s", version)
    return specs


def tool_specs_for(version: "ExtensionVersion") -> list[ExtensionToolSpec]:
    """
    Return an installed version's tools, as they were saved when it was installed.

    A version that was installed before Smarter saved them is inspected the first time, and its tools are saved. If
    that fails, e.g. because the worker is restarting, the next attempt is made after :data:`FAILURE_CACHE_SECONDS`.

    :param version: The installed version.
    :returns: The tools.
    :raises SmarterExtensionLoadError: If the version had to be inspected, and couldn't be.
    """
    if version.tool_specs is not None:
        return parse_tool_specs(version.extension.slug, version.tool_specs, version.parsed_manifest)
    key = f"{FAILURE_CACHE_KEY_PREFIX}{version.sha256}"
    failure = lazy_cache.get(key)
    if failure:
        raise SmarterExtensionLoadError(str(failure))
    try:
        specs = save_tool_specs(version)
    except SmarterExtensionLoadError as e:
        lazy_cache.set(key, e.message, timeout=FAILURE_CACHE_SECONDS)
        raise
    return specs


__all__ = [
    "EXTENSION_INSPECTION_KIND",
    "ExtensionInspectionCall",
    "ExtensionToolSpec",
    "TOOL_SPECS",
    "execute_inspection_call",
    "inspect_extension",
    "parse_tool_specs",
    "sandbox_problem",
    "save_tool_specs",
    "tool_specs_for",
    "tools_are_sandboxed",
]
