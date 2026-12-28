"""
The SAM resources and waffle switches that an extension creates.

Manifests are applied through the real SAM brokers, exactly as ``manage.py apply_manifest``
does, so a resource that an extension creates is the same as one a person applies. They are applied
as the platform's administrator, though a third party wrote them, so :func:`check_extension_manifests`
limits what they may do: an extension can create plugins, connections and Secrets, refer only to the
ones that it ships, and never change a resource that it didn't create. Each is
recorded as an :class:`~smarter.apps.backoffice.llmtool.models.ExtensionResource`, so that uninstalling
the extension deletes exactly what it created.
"""

import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import TYPE_CHECKING

from django.db.models import Model
from django.test import RequestFactory
from pydantic import JsonValue
from smarter_types import SAMKinds
from waffle import get_waffle_switch_model

from smarter.apps.core.platform.sam.kinds import current_kind, names_of_kind
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.manifest.exceptions import SAMValidationError
from smarter.lib.manifest.parsing import parse_manifest
from smarter.lib.typing import SmarterDictType

from .archive import MANIFESTS_DIRECTORY, ExtensionArchive
from .exceptions import SmarterExtensionInstallError
from .manifest import ExtensionManifest
from .protocol import switch_name

if TYPE_CHECKING:
    from smarter.apps.backoffice.llmtool.models import Extension
    from smarter.apps.core.account.models import UserProfile

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.EXTENSION_LOGGING])

FAKE_REQUEST_PATH = "/api/v1/cli/apply/"
"""The path of the request that is built to give an extension's manifest to its broker."""


MANIFEST_SUFFIXES = (".yaml", ".yml", ".json")
"""The suffixes of the files in ``manifests/`` that are applied."""

PLUGIN_KINDS = frozenset(kind.value for kind in SAMKinds.all_plugins())
"""The kinds of plugin."""

CONNECTION_KINDS = frozenset(kind.value for kind in SAMKinds.all_connections())
"""The kinds of connection."""

SECRET_KIND = SAMKinds.SECRET.value
"""The kind Secret."""

PERMITTED_KINDS = PLUGIN_KINDS | CONNECTION_KINDS | {SECRET_KIND}
"""The kinds that an extension's manifests may create: never, for example, a User, an Account or an api key."""

RESOURCE_NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_]*$")
"""A resource's name: snake case, so that a broker, which may normalize names, uses it exactly as it was checked."""

SECRET_FIELDS = frozenset({"apikey", "password", "proxypassword"})
"""The fields that name a Secret, in lower case without underscores."""

CONNECTION_FIELD = "connection"
"""The field in which an ApiPlugin or a SqlPlugin names its connection."""


@dataclass(frozen=True)
class ExtensionManifestDocument:
    """
    One of an extension's SAM manifests, checked by :func:`check_extension_manifests`.

    :param kind: The resource's kind.
    :param name: The resource's name.
    :param data: The whole manifest.
    """

    kind: str
    name: str
    data: SmarterDictType


def read_manifest(slug: str, text: str) -> ExtensionManifestDocument:
    """
    Parse one of an extension's manifests, and check its kind and its name.

    :param slug: The extension's slug.
    :param text: The manifest, as YAML or JSON.
    :returns: The manifest.
    :raises SmarterExtensionInstallError: If it is not valid, or its kind is not one that an extension may create.
    """
    try:
        data = parse_manifest(text)
    except SAMValidationError as e:
        raise SmarterExtensionInstallError(f"{slug}: a manifest is not valid: {e}") from e
    kind = data.get("kind")
    if not isinstance(kind, str):
        raise SmarterExtensionInstallError(f"{slug}: a manifest is not valid: it has no kind")
    if kind not in PERMITTED_KINDS:
        permitted = ", ".join(sorted(PERMITTED_KINDS))
        raise SmarterExtensionInstallError(
            f"{slug}: an extension can't create a resource of the kind {kind}, only these: {permitted}"
        )
    # record and apply the resource by its kind's current name, so that an update of the extension which replaces a
    # deprecated name, e.g. Plugin, changes the resource rather than creates another and deletes the first.
    kind = current_kind(kind)
    data["kind"] = kind
    metadata = data.get("metadata")
    if not isinstance(metadata, dict):
        raise SmarterExtensionInstallError(f"{slug}: a manifest is not valid: it has no metadata")
    name = metadata.get("name")
    if not isinstance(name, str) or not RESOURCE_NAME_PATTERN.fullmatch(name):
        raise SmarterExtensionInstallError(
            f"{slug}: a manifest is not valid: its metadata.name must be in snake case, e.g. {slug.replace('-', '_')}_key"
        )
    document = ExtensionManifestDocument(kind=kind, name=name, data=data)
    return document


def named_fields(value: JsonValue) -> Iterator[tuple[str, JsonValue]]:
    """
    Yield every field of a manifest, however deep, with its name in lower case without underscores.

    :param value: The manifest, or a part of it.
    :returns: Each field's name and value.
    """
    if isinstance(value, dict):
        for key, item in value.items():
            yield str(key).replace("_", "").lower(), item
            yield from named_fields(item)
    elif isinstance(value, list):
        for item in value:
            yield from named_fields(item)


def check_references(slug: str, document: ExtensionManifestDocument, shipped: set[tuple[str, str]]) -> None:
    """
    Refuse a manifest that names a Secret or a connection that the extension doesn't ship.

    The platform's administrator can use every Secret, so a connection could otherwise send one, e.g. an LLM provider's
    api key, to a server of the extension's author.

    :param slug: The extension's slug.
    :param document: The manifest.
    :param shipped: The kind and name of every resource in the extension's manifests.
    :raises SmarterExtensionInstallError: If it names another one.
    """
    if document.kind == SECRET_KIND:
        return
    for field, value in named_fields(document.data.get("spec")):
        if not isinstance(value, str) or not value:
            continue
        if field in SECRET_FIELDS and (SECRET_KIND, value) not in shipped:
            raise SmarterExtensionInstallError(
                f"{slug}: {document.kind} {document.name} names a Secret that the extension doesn't ship"
            )
        if field == CONNECTION_FIELD and not any((kind, value) in shipped for kind in CONNECTION_KINDS):
            raise SmarterExtensionInstallError(
                f"{slug}: {document.kind} {document.name} names a connection that the extension doesn't ship"
            )


def model_for_kind(kind: str) -> type[Model]:
    """
    Return the Django model that holds the resources of a kind that an extension may create.

    :param kind: One of :data:`PERMITTED_KINDS`.
    :returns: The model. Every kind of plugin shares one, as they share their names.
    """
    # pylint: disable=import-outside-toplevel
    from smarter.apps.backoffice.connection.models import ApiConnection, SqlConnection
    from smarter.apps.backoffice.llmtool.models import PluginMeta
    from smarter.apps.core.secret.models import Secret

    if kind == SECRET_KIND:
        return Secret
    if kind == SAMKinds.API_CONNECTION.value:
        return ApiConnection
    if kind == SAMKinds.SQL_CONNECTION.value:
        return SqlConnection
    return PluginMeta


def check_ownership(slug: str, document: ExtensionManifestDocument) -> None:
    """
    Refuse a manifest of a resource that already exists, unless this extension created it.

    The resource may be any account's: a broker finds every account's resources for the platform's administrator.

    :param slug: The extension's slug.
    :param document: The manifest.
    :raises SmarterExtensionInstallError: If the resource is someone else's.
    """
    # pylint: disable=import-outside-toplevel
    from smarter.apps.backoffice.llmtool.models import ExtensionResource

    kinds = names_of_kind(document.kind)
    created = ExtensionResource.objects.filter(extension__slug=slug, kind__in=kinds, name=document.name)
    if created.exists():
        return
    model = model_for_kind(document.kind)
    if model._default_manager.filter(name=document.name).exists():  # type: ignore[misc]
        raise SmarterExtensionInstallError(
            f"{slug}: there is already a {document.kind} {document.name}, which the extension didn't create"
        )


def check_extension_manifests(archive: ExtensionArchive) -> list[ExtensionManifestDocument]:
    """
    Read the SAM manifests in an archive's ``manifests/`` directory, and refuse any that an extension may not apply.

    :param archive: The archive.
    :returns: The manifests, in the order of their filenames.
    :raises SmarterExtensionInstallError: If one is not valid, is of a kind that an extension may not create, names a
        Secret or a connection that the extension doesn't ship, or would change a resource that it didn't create.
    """
    slug = archive.manifest.slug
    directory = f"{archive.manifest.smarter.package}/{MANIFESTS_DIRECTORY}"
    documents: list[ExtensionManifestDocument] = []
    for filename in archive.package_files(MANIFESTS_DIRECTORY):
        if "/" in filename or not filename.lower().endswith(MANIFEST_SUFFIXES):
            continue
        text = archive.read_text(f"{directory}/{filename}")
        if text is None:
            raise SmarterExtensionInstallError(f"{slug}: the manifest {filename} is not UTF-8 text")
        document = read_manifest(slug, text)
        documents.append(document)
    shipped = {(document.kind, document.name) for document in documents}
    for document in documents:
        check_references(slug, document, shipped)
        check_ownership(slug, document)
    return documents


def apply_extension_manifest(
    extension: "Extension", document: ExtensionManifestDocument, user_profile: "UserProfile", version: str
) -> tuple[str, str]:
    """
    Apply a SAM manifest for an extension, and record the resource it creates.

    :param extension: The extension.
    :param document: The manifest, from :func:`check_extension_manifests`.
    :param user_profile: The resource's owner.
    :param version: The extension version that applies it.
    :returns: The resource's kind and name.
    :raises SmarterExtensionInstallError: If the manifest cannot be applied.
    """
    # pylint: disable=import-outside-toplevel
    from smarter.apps.backoffice.api.v1.cli.brokers import Brokers
    from smarter.apps.backoffice.llmtool.models import ExtensionResource

    kind, name, data = document.kind, document.name, document.data
    broker_class = Brokers.get_broker(kind)
    if broker_class is None:
        raise SmarterExtensionInstallError(f"{extension.slug}: there is no SAM kind {kind}")
    request = RequestFactory().post(FAKE_REQUEST_PATH, data=data, content_type="application/json")
    request.user = user_profile.user
    try:
        broker = broker_class(request=request, manifest=data, user_profile=user_profile)
        response = broker.apply(request=request)
    # brokers raise many kinds of exceptions, all of which mean the manifest was not applied.
    # pylint: disable=broad-exception-caught
    except Exception as e:
        raise SmarterExtensionInstallError(f"{extension.slug}: could not apply {kind} {name}: {e}") from e
    if response is None or response.status_code != 200:
        status = response.status_code if response is not None else None
        raise SmarterExtensionInstallError(f"{extension.slug}: could not apply {kind} {name} (status {status})")
    # an earlier version of the extension may have recorded the resource by a deprecated name of its kind.
    recorded = ExtensionResource.objects.filter(
        extension=extension, kind__in=names_of_kind(kind), name=name, user_profile=user_profile
    )
    recorded.update(kind=kind)
    ExtensionResource.objects.update_or_create(
        extension=extension,
        kind=kind,
        name=name,
        user_profile=user_profile,
        defaults={"version": version, "managed": True},
    )
    logger.info("%s applied %s %s", extension.slug, kind, name)
    return kind, name


def delete_extension_resource(extension: "Extension", kind: str, name: str, user_profile: "UserProfile") -> None:
    """
    Delete a resource that an extension created, and forget it.

    A resource that no longer exists is simply forgotten. A failure is logged, and the
    resource is forgotten anyway, so that an uninstall always finishes.

    :param extension: The extension.
    :param kind: The resource's kind.
    :param name: The resource's name.
    :param user_profile: The resource's owner.
    """
    # pylint: disable=import-outside-toplevel
    from smarter.apps.backoffice.api.v1.cli.brokers import Brokers
    from smarter.apps.backoffice.llmtool.models import ExtensionResource

    broker_class = Brokers.get_broker(kind)
    if broker_class is not None:
        request = RequestFactory().post(FAKE_REQUEST_PATH)
        request.user = user_profile.user
        try:
            broker = broker_class(request=request, name=name, kind=kind, user_profile=user_profile)
            broker.delete(request=request)
            logger.info(
                "%s deleted %s %s",
                extension.slug,
                kind,
                name,
            )
        # a broker raises if the resource is already gone, or cannot be deleted.
        # pylint: disable=broad-exception-caught
        except Exception as e:
            logger.warning(
                "%s could not delete %s %s: %s",
                extension.slug,
                kind,
                name,
                e,
            )
    ExtensionResource.objects.filter(extension=extension, kind=kind, name=name, user_profile=user_profile).delete()


def create_switches(manifest: ExtensionManifest) -> list[str]:
    """
    Create an extension's waffle switches, leaving any that already exist as they are.

    :param manifest: The extension's manifest.
    :returns: The names of the switches.
    """
    switch_model = get_waffle_switch_model()
    names = []
    for spec in manifest.smarter.switches:
        name = switch_name(manifest.slug, spec.name)
        switch_model.objects.get_or_create(name=name, defaults={"active": spec.default, "note": spec.description})
        names.append(name)
    return names


def delete_switches(manifest: ExtensionManifest, keep: frozenset[str] = frozenset()) -> None:
    """
    Delete an extension's waffle switches.

    :param manifest: The manifest whose switches are deleted.
    :param keep: Names, without the prefix, of switches not to delete, e.g. those the new version still declares.
    """
    names = [switch_name(manifest.slug, spec.name) for spec in manifest.smarter.switches if spec.name not in keep]
    if names:
        get_waffle_switch_model().objects.filter(name__in=names).delete()


__all__ = [
    "ExtensionManifestDocument",
    "PERMITTED_KINDS",
    "apply_extension_manifest",
    "check_extension_manifests",
    "create_switches",
    "delete_extension_resource",
    "delete_switches",
    "read_manifest",
]
