"""
The manifests of a person's app: what App Builder may write, and the platform's resources that they would replace.

A manifest is checked before it is saved, so that every manifest of a project can be read, names one resource of a kind
that App Builder makes, passes its kind's own validation, and holds no credential.
"""

import re
from dataclasses import dataclass
from typing import Optional

import yaml
from django.db.models import Q
from pydantic import JsonValue

from smarter.apps.backoffice.api.repositories.loader import yaml_error_message
from smarter.apps.backoffice.api.v1.cli.brokers import Brokers
from smarter.apps.backoffice.api.v1.cli.validation import validate_manifest
from smarter.apps.backoffice.guardrail.manifest.enum import SAMGuardrailDetector
from smarter.apps.backoffice.guardrail.services.strategies.detectors import detect
from smarter.apps.core.account.caching import smarter_cached_objects
from smarter.apps.core.account.models import MetaDataWithOwnershipModel, UserProfile
from smarter.apps.core.platform.sam.kinds import SAMKinds, kind_of_instance
from smarter.lib.django.http.serializers import is_sensitive_body_key
from smarter.lib.django.validators import SmarterValidator
from smarter.lib.typing import SmarterDictType

from .const import MAXIMUM_FILE_LENGTH
from .models.app_file import MAXIMUM_PATH_LENGTH

# "src/", one of the repository's three folders, any number of subfolders, then the file. Every name is in lower case,
# and starts with a letter or a digit, so that no path can leave the repository.
MANIFEST_PATH = re.compile(r"^src/(?:core|backoffice|frontoffice)(?:/[a-z0-9][a-z0-9_-]*)+\.yaml$")
"""The path of a manifest in an app's repository, e.g. ``src/frontoffice/llm-clients/clinic-front-desk.yaml``."""

SNAKE_CASE = re.compile(SmarterValidator.VALID_SNAKE_CASE)
"""The form of a resource's name.

It is matched here, because :class:`~smarter.lib.django.validators.SmarterValidator`'s own check logs a value that it
refuses, and this one may be a credential.
"""

REFUSED_KINDS: dict[str, str] = {
    SAMKinds.SECRET.value: "A Secret's manifest would hold its value. Ask for the Secret by its name instead.",
    SAMKinds.AUTH_TOKEN.value: "The person creates API keys in the web console.",
    SAMKinds.ACCOUNT.value: "An administrator manages accounts in the web console.",
    SAMKinds.USER.value: "An administrator manages users in the web console.",
    SAMKinds.PROMPT.value: "A Prompt is a chat session, which Smarter makes itself.",
}
"""The kinds that App Builder doesn't write, and what the LLM is told instead."""

CREDENTIAL_DETECTORS = [
    SAMGuardrailDetector.API_KEY.value,
    SAMGuardrailDetector.AWS_ACCESS_KEY.value,
    SAMGuardrailDetector.JWT.value,
    SAMGuardrailDetector.PRIVATE_KEY.value,
]
"""The guardrails' detectors that recognize a credential by its form."""

MAXIMUM_ERRORS = 20
"""The most validation errors that the LLM reads at once."""


class ManifestRefusedError(Exception):
    """A manifest can't be saved.

    Its message tells the LLM what to correct, and never repeats a credential.

    It is a plain exception, because a :class:`~smarter.common.exceptions.SmarterValueError` logs its message, and what a
    person builds is private.
    """


@dataclass(frozen=True)
class ManifestIdentity:
    """Which resource a manifest declares."""

    kind: str
    name: str


def credential_field(value: JsonValue, path: str = "") -> Optional[str]:
    """
    Return the first field that is named for a credential, and holds something other than a Secret's name.

    In a manifest, a field such as ``password`` or ``apiKey`` names the Secret that holds the credential, so its value is
    in snake_case. Anything else there is probably the credential itself.

    :param value: The manifest, or a part of it.
    :param path: Where that part is, e.g. ``spec.connection``.
    :returns: The field's path, or None. Its value is never returned.
    """
    if isinstance(value, list):
        children = [(str(position), item) for position, item in enumerate(value)]
    elif isinstance(value, dict):
        children = list(value.items())
    else:
        return None
    for key, item in children:
        child_path = f"{path}.{key}" if path else key
        is_named = isinstance(item, str) and is_sensitive_body_key(key)
        if is_named and item and SNAKE_CASE.fullmatch(str(item)) is None:
            return child_path
        found = credential_field(item, child_path)
        if found is not None:
            return found
    return None


def check_credentials(content: str, manifest: SmarterDictType) -> None:
    """
    Refuse a manifest that holds a credential, without repeating it.

    :param content: The manifest's text, comments included.
    :param manifest: The manifest.
    :raises ManifestRefusedError: If it does, with where to look.
    """
    advice = "Ask for a Secret, and name it here."
    if detect(content, CREDENTIAL_DETECTORS):
        raise ManifestRefusedError(f"content: it holds what looks like a key or a token. {advice}")
    field = credential_field(manifest)
    if field is not None:
        raise ManifestRefusedError(f"{field}: it must be the name of a Secret, in snake_case. {advice}")


def identity_of(manifest: SmarterDictType) -> ManifestIdentity:
    """
    Return which resource a manifest declares, if App Builder may write it.

    :param manifest: The manifest.
    :returns: Its kind and name.
    :raises ManifestRefusedError: If its kind is one of :data:`REFUSED_KINDS`, or its name isn't in snake_case.
    """
    kind = manifest.get("kind")
    refusal = REFUSED_KINDS.get(str(kind))
    if refusal is not None:
        raise ManifestRefusedError(f"kind: App Builder doesn't write a {kind}. {refusal}")
    metadata = manifest.get("metadata")
    name = metadata.get("name") if isinstance(metadata, dict) else None
    # the name is checked here, because the platform converts one that isn't in snake_case, and the project would then
    # know the resource by a name that it doesn't have.
    if not isinstance(name, str) or SNAKE_CASE.fullmatch(name) is None:
        raise ManifestRefusedError("metadata.name: it must be in snake_case, e.g. clinic_front_desk.")
    return ManifestIdentity(kind=str(kind), name=name)


def parse(content: str) -> SmarterDictType:
    """
    Parse a manifest's text.

    :param content: The text.
    :returns: The manifest.
    :raises ManifestRefusedError: If it isn't valid YAML, with the line, or isn't one YAML object.
    """
    try:
        manifest = yaml.safe_load(content)
    except yaml.YAMLError as e:
        raise ManifestRefusedError(f"content: it isn't valid YAML: {yaml_error_message(e)}") from e
    if not isinstance(manifest, dict):
        raise ManifestRefusedError("content: it must be one object, with apiVersion, kind, metadata and spec.")
    return manifest


def check_manifest(path: str, content: str) -> ManifestIdentity:
    """
    Check a manifest before it is saved in a project.

    :param path: Its path in the app's repository.
    :param content: Its text.
    :returns: Its kind and name.
    :raises ManifestRefusedError: If it can't be saved, with everything that the LLM needs to correct it.
    """
    if len(path) > MAXIMUM_PATH_LENGTH or MANIFEST_PATH.fullmatch(path) is None:
        raise ManifestRefusedError(
            "path: it must be in src/core/, src/backoffice/ or src/frontoffice/, in lower case, and end in .yaml, "
            "e.g. src/frontoffice/llm-clients/clinic-front-desk.yaml."
        )
    if len(content) > MAXIMUM_FILE_LENGTH:
        raise ManifestRefusedError(f"content: it is longer than {MAXIMUM_FILE_LENGTH} characters.")
    manifest = parse(content)
    identity = identity_of(manifest)
    check_credentials(content, manifest)
    validation = validate_manifest(manifest, external_checks=False)
    if not validation.valid:
        lines = []
        for error in validation.errors[:MAXIMUM_ERRORS]:
            location = ".".join(str(part) for part in error.loc)
            lines.append(f"{location}: {error.message}")
        raise ManifestRefusedError("; ".join(lines))
    return identity


def resources_in_reach(user_profile: UserProfile, identity: ManifestIdentity) -> list[MetaDataWithOwnershipModel]:
    """
    Return the resources of a kind's model that have a name, and that a person's manifests may name.

    An apply looks among the person's resources, then their account administrator's, then the platform's. So does this,
    among everyone of the account.

    :param user_profile: The person.
    :param identity: The kind and the name.
    :returns: The resources, the person's own first, then their account's. The plugins of every kind are rows of one model,
        as are the connections, so one may be of another kind.
    """
    broker_class = Brokers.get_broker(identity.kind)
    if broker_class is None:
        return []
    model = broker_class.ORMMetaModelClass
    if not issubclass(model, MetaDataWithOwnershipModel):
        return []
    in_reach = Q(user_profile__account=user_profile.account) | Q(
        user_profile__account=smarter_cached_objects.smarter_account
    )
    rows = model.objects.filter(in_reach, name=identity.name).select_related("user_profile__user")

    def distance(resource: MetaDataWithOwnershipModel) -> int:
        if resource.user_profile == user_profile:
            return 0
        return 1 if resource.user_profile.account == user_profile.account else 2

    return sorted(rows, key=distance)


def existing_owner(user_profile: UserProfile, identity: ManifestIdentity) -> Optional[UserProfile]:
    """
    Return who owns a resource that has a manifest's kind and name already, where applying the manifest would find it.

    :param user_profile: The person.
    :param identity: The manifest's kind and name.
    :returns: The owner, the person themselves first, or None if the name is free, or nobody owns the kind's resources.
    """
    resources = resources_in_reach(user_profile, identity)
    return resources[0].user_profile if resources else None


def own_resource(user_profile: UserProfile, identity: ManifestIdentity) -> Optional[MetaDataWithOwnershipModel]:
    """
    Return a person's own resource of a manifest's kind and name.

    :param user_profile: The person.
    :param identity: The manifest's kind and name.
    :returns: The resource, or None if they have none, or nobody owns the kind's resources, e.g. a Budget.
    """
    broker_class = Brokers.get_broker(identity.kind)
    if broker_class is None:
        return None
    model = broker_class.ORMMetaModelClass
    if not issubclass(model, MetaDataWithOwnershipModel):
        return None
    resource = model.objects.filter(user_profile=user_profile, name=identity.name).first()
    # the plugins of every kind are rows of one model, as are the connections.
    if resource is None or kind_of_instance(resource) != identity.kind:
        return None
    return resource


__all__ = [
    "MANIFEST_PATH",
    "REFUSED_KINDS",
    "ManifestIdentity",
    "ManifestRefusedError",
    "check_manifest",
    "credential_field",
    "existing_owner",
    "own_resource",
    "resources_in_reach",
]
