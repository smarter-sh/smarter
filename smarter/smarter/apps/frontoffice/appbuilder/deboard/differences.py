"""
Differences: how Smarter finds out whether an app's files still describe what is on the platform.

The manifests in an app's repository describe the app's resources. The two can diverge: a user edits a manifest without
applying it, or changes an LLMClient in the web console. A user who takes the app elsewhere takes the manifests, and
needs to know what they lack. The README of the Deboard archive therefore lists every difference that ``differences.py``
finds.

**How it works**

:func:`differences_of` checks each manifest of the app, in two steps:

1. **Has the manifest changed since it was applied?** App Builder records a digest of each manifest that it applies.
   :func:`difference_of` compares the digest with the current text, which finds the manifests that are ``new``,
   ``modified`` or ``deleted``.
2. **Has the resource changed since it was applied?** If the manifest is unchanged, :func:`compare_applied` compares it
   with the platform's current description of the resource, field by field.

For example, a user changes the greeting of the clinic's LLMClient in the web console. The manifest still has the old
greeting:

.. code-block:: python

   manifest = {"config": {"prompt": {"appWelcomeMessage": "Hello"}}}
   described = {"config": {"prompt": {"appWelcomeMessage": "Welcome", "defaultMaxTokens": 2048}}}
   different_fields(manifest, described, "spec")  # ["spec.config.prompt.appWelcomeMessage"]

:func:`different_fields` ignores ``defaultMaxTokens``, because a field that only the platform has is a default value. It
also ignores differences that have no effect, such as the order of a list of names, or the number ``1`` and the text
``"1"``.

An :class:`AppDifference` names the fields that differ, and never includes their values.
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
"""How a manifest differs from its resource.

- ``new``: the manifest was never applied.
- ``modified``: the manifest was modified after it was last applied.
- ``deleted``: the manifest was deleted, but its resource still exists on the platform.
- ``missing``: the manifest was applied, but the user no longer owns such a resource, because the resource was deleted
  or the manifest now specifies another name.
- ``changed``: the resource was modified on the platform after the manifest was applied.
- ``unknown``: the comparison failed, because the resource or the manifest could not be read.
"""

PLATFORM_FIELDS = frozenset({"deployed"})
"""Fields that are excluded from the comparison, because the platform sets them when an LLMClient is deployed."""


class AppDifference(AppBuilderModel):
    """
    One manifest that doesn't match its resource on the platform, and in what way.

    Smarter compares every manifest of the app with the platform when it builds the archive with which a user takes the
    app elsewhere. The archive contains the manifests and not the resources, so each difference is something that the
    user would lose or be surprised by. The README of the archive lists the differences, and so does the page, from the
    ``differences`` of an ``AppDeboard``.

    **Fields**

    - ``state``: ``new`` if the manifest was never applied, ``modified`` if it changed since, and ``deleted`` if it is
      gone while its resource still exists. ``missing`` if the resource no longer exists under this name, ``changed`` if
      the resource was changed on the platform, and ``unknown`` if Smarter could not compare the two.
    - ``path``, ``kind`` and ``name``: the manifest's path in the project, and the kind and name of its resource.
    - ``fields``: for ``changed``, the paths of the fields whose values differ, such as
      ``spec.config.prompt.appWelcomeMessage``. The values are never included. The list is empty for every other state.
    """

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
    Return whether two values of a field are equivalent.

    :param first: The manifest's value.
    :param second: The platform's value.
    :returns: True if the values are equal, if they differ only in type (e.g. a number and its text representation), or
        if both are empty.
    """
    empty: tuple[JsonValue, ...] = (None, "", [], {})
    if first in empty and second in empty:
        return True
    first_text = str(first).strip()
    second_text = str(second).strip()
    if isinstance(first, bool) or isinstance(second, bool):
        # header values are stored as text, e.g. "True" for True.
        return first_text.lower() == second_text.lower()
    if first_text == second_text:
        return True
    try:
        return Decimal(first_text) == Decimal(second_text)
    except InvalidOperation:
        return False


def plain_name(name: str) -> str:
    """
    Normalize a field name for comparison.

    Some manifests accept both the camelCase and the snake_case form of a name, e.g. ``searchType`` and ``search_type``.

    :param name: The field name.
    :returns: The name in lower case, without underscores.
    """
    return name.replace("_", "").lower()


def without_order(values: list[JsonValue]) -> list[JsonValue]:
    """
    Sort a list of strings, e.g. the names of an LLMClient's guardrails, so that it can be compared regardless of order.

    The platform may return names in a different order than the manifest lists them.

    :param values: The list.
    :returns: The sorted strings, or the original list if it contains any other type.
    """
    names = [value for value in values if isinstance(value, str)]
    if len(names) != len(values):
        return values
    return list(sorted(names))


def different_fields(manifest: JsonValue, described: JsonValue, path: str) -> list[str]:
    """
    Return the paths of the manifest's fields whose values differ on the platform.

    Fields that are present only in the platform's description are defaults, and are ignored.

    :param manifest: The manifest, or a part of it.
    :param described: The corresponding part of the platform's description.
    :param path: The path of that part, e.g. ``spec.config``.
    :returns: The paths of the fields.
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
    Compare a manifest with the platform's description of its resource.

    Only ``spec`` and ``metadata.description`` are compared. Other metadata, such as tags, annotations and the version,
    does not affect the behavior of the resource.

    :param manifest: The manifest.
    :param described: The platform's description of the resource.
    :returns: The paths of the fields that differ.
    """
    metadata = manifest.get("metadata") or {}
    description = {key: value for key, value in metadata.items() if key == "description"}
    fields = different_fields(description, described.get("metadata"), "metadata")
    fields.extend(different_fields(manifest.get("spec"), described.get("spec"), "spec"))
    return fields


def compare_applied(project: AppProject, file: AppFile) -> tuple[Optional[DifferenceState], list[str]]:
    """
    Compare a manifest that has not changed since it was applied with its resource.

    :param project: The project.
    :param file: The manifest.
    :returns: The state, or None if there is no difference, and the paths of the fields that differ.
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
    Compare all of an app's manifests with the platform.

    :param project: The project.
    :returns: The differences, ordered by path.
    """
    differences = []
    for file in AppFile.objects.filter(project=project).exclude(kind="").order_by("path"):
        difference = difference_of(project, file)
        if difference is not None:
            differences.append(difference)
    return differences


__all__ = ["AppDifference", "DifferenceState", "different_fields", "differences_of"]
