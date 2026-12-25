"""
What an app's repository and the platform disagree on.

App Builder knows what it applied last. The platform's own description of each resource says whether somebody has changed
or deleted it since, e.g. in the web console.
"""

from decimal import Decimal, InvalidOperation
from typing import Literal, Optional

from pydantic import Field, JsonValue

from smarter.apps.core.platform import services
from smarter.apps.frontoffice.appbuilder.contract_base import AppBuilderModel
from smarter.apps.frontoffice.appbuilder.manifests import (
    ManifestIdentity,
    ManifestRefusedError,
    own_resource,
    parse,
)
from smarter.apps.frontoffice.appbuilder.models import AppFile, AppProject
from smarter.lib.typing import SmarterDictType

DifferenceState = Literal["new", "modified", "deleted", "missing", "changed", "unknown"]
"""
How a manifest and its resource differ.

- ``new``: the manifest was never applied.
- ``modified``: the manifest changed since it was applied.
- ``deleted``: the manifest was deleted, and its resource is still on the platform.
- ``missing``: the manifest was applied, and the person has no such resource now. Somebody deleted it, or the manifest gives
  it another name now.
- ``changed``: the resource was changed on the platform since.
- ``unknown``: the resource can't be read, so nobody knows.
"""

PLATFORM_FIELDS = frozenset({"deployed"})
"""The fields that the platform sets by itself, when an LLMClient is deployed."""


class AppDifference(AppBuilderModel):
    """A manifest that differs from its resource."""

    state: DifferenceState
    path: str = Field(..., description="The manifest's path in the app's repository.")
    kind: str
    name: str
    fields: list[str] = Field(
        default_factory=list,
        description="The manifest's fields that the platform has another value of, never the values.",
    )


def same_value(first: JsonValue, second: JsonValue) -> bool:
    """
    Whether two values of a field mean the same.

    :param first: The manifest's value.
    :param second: The platform's value.
    :returns: True if they are equal, or are the same but for one being written as text, or are both empty.
    """
    empty: tuple[JsonValue, ...] = (None, "", [], {})
    if first in empty and second in empty:
        return True
    first_text = str(first).strip()
    second_text = str(second).strip()
    if isinstance(first, bool) or isinstance(second, bool):
        # a header's value is saved as text: True as "True".
        return first_text.lower() == second_text.lower()
    if first_text == second_text:
        return True
    try:
        return Decimal(first_text) == Decimal(second_text)
    except InvalidOperation:
        return False


def plain_name(name: str) -> str:
    """
    Return a field's name in the one form of ``searchType`` and ``search_type``, both of which some manifests accept.

    :param name: The name.
    :returns: The name in lower case, without underscores.
    """
    return name.replace("_", "").lower()


def without_order(values: list[JsonValue]) -> list[JsonValue]:
    """
    Return a list in an order of its own, if it is one of names, e.g. an LLMClient's guardrails.

    The platform lists the names in another order than the manifest does.

    :param values: The list.
    :returns: The names, sorted, or the same list if it holds anything else.
    """
    names = [value for value in values if isinstance(value, str)]
    if len(names) != len(values):
        return values
    return list(sorted(names))


def different_fields(manifest: JsonValue, described: JsonValue, path: str) -> list[str]:
    """
    Return the fields of a manifest that the platform has another value of.

    A field that only the platform's description has is a default, and is left out.

    :param manifest: The manifest, or a part of it.
    :param described: The same part of the platform's description.
    :param path: Where that part is, e.g. ``spec.config``.
    :returns: The fields' paths.
    """
    fields = []
    if isinstance(manifest, dict):
        others = {}
        if isinstance(described, dict):
            others = {plain_name(str(key)): value for key, value in described.items()}
        for key, value in manifest.items():
            if key not in PLATFORM_FIELDS:
                other = others.get(plain_name(str(key)))
                fields.extend(different_fields(value, other, f"{path}.{key}"))
        return fields
    if isinstance(manifest, list) and isinstance(described, list):
        if len(manifest) != len(described):
            return [path]
        pairs = zip(without_order(manifest), without_order(described))
        if any(different_fields(value, other, path) for value, other in pairs):
            return [path]
        return []
    return [] if same_value(manifest, described) else [path]


def compared(manifest: SmarterDictType, described: SmarterDictType) -> list[str]:
    """
    Return the fields of a manifest that the platform has another value of.

    :param manifest: The manifest.
    :param described: The platform's description of the resource.
    :returns: The fields' paths. The tags, the annotations and the version, which change nothing of what the resource does,
        aren't compared.
    """
    metadata = manifest.get("metadata") or {}
    description = {key: value for key, value in metadata.items() if key == "description"}
    fields = different_fields(description, described.get("metadata"), "metadata")
    fields.extend(different_fields(manifest.get("spec"), described.get("spec"), "spec"))
    return fields


def compare_applied(project: AppProject, file: AppFile) -> tuple[Optional[DifferenceState], list[str]]:
    """
    Compare a manifest that is as it was applied with its resource.

    :param project: The project.
    :param file: The manifest.
    :returns: How they differ, or None if they don't, and the fields that do.
    """
    resource = own_resource(project.user_profile, ManifestIdentity(kind=file.kind, name=file.name))
    if resource is None:
        return "missing", []
    described, _ = services.manifest_data(file.kind, resource, reader=project.user_profile.user)
    if described is None:
        return "unknown", []
    try:
        manifest = parse(file.content)
    except ManifestRefusedError:
        return "unknown", []
    fields = compared(manifest, described)
    return ("changed" if fields else None), fields


def difference_of(project: AppProject, file: AppFile) -> Optional[AppDifference]:
    """
    Compare a manifest with the platform.

    :param project: The project.
    :param file: The manifest.
    :returns: The difference, or None if there is none.
    """
    state = file.state
    if state is None:
        return None
    if state == "new":
        return AppDifference(state="new", path=file.path, kind=file.kind, name=file.name)
    if state != "applied":
        is_gone = own_resource(project.user_profile, ManifestIdentity(kind=file.kind, name=file.name)) is None
        if is_gone and state == "deleted":
            return None
        return AppDifference(state="missing" if is_gone else state, path=file.path, kind=file.kind, name=file.name)
    found, fields = compare_applied(project, file)
    if found is None:
        return None
    return AppDifference(state=found, path=file.path, kind=file.kind, name=file.name, fields=fields)


def differences_of(project: AppProject) -> list[AppDifference]:
    """
    Compare an app's repository with the platform.

    :param project: The project.
    :returns: Each manifest that differs from its resource, by path. Empty if they agree.
    """
    differences = []
    for file in AppFile.objects.filter(project=project).exclude(kind="").order_by("path"):
        difference = difference_of(project, file)
        if difference is not None:
            differences.append(difference)
    return differences


__all__ = ["AppDifference", "DifferenceState", "different_fields", "differences_of"]
