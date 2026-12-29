"""
Validation: how Smarter ensures that every manifest that App Builder saves is correct and safe.

App Builder's LLM writes manifests, and an LLM makes mistakes: a misspelled field, a kind that does not exist, or a
password in the place of a Secret's name. ``manifests.py`` validates each manifest before App Builder saves it, so that
every saved manifest:

- **has a path in** ``src/``, which :data:`MANIFEST_PATH` defines;
- **is one YAML object**, which :func:`parse` can read;
- **declares a kind that App Builder supports**, and a name in snake_case, which :func:`identity_of` checks.
  :data:`REFUSED_KINDS` lists the kinds that App Builder does not write;
- **contains no credential**, which :func:`check_credentials` checks;
- **is valid for its kind**, according to the kind's own SAM model.

A user can also edit a manifest in a connected folder, on their own computer. Smarter saves the user's version as it is,
and validates it when the manifest is applied.

**How it works**

:func:`check_manifest` performs all of the checks. If a check fails, :func:`check_manifest` raises a
:class:`ManifestRefusedError`. Smarter sends the message to the LLM, and the LLM corrects the manifest. For example, the
LLM writes a password into the manifest of a clinic's database connection:

.. code-block:: python

   content = '''
   apiVersion: smarter.sh/v1
   kind: SqlConnection
   metadata: {name: clinic_db}
   spec:
     connection: {password: "Tr0ub4dor&3"}
   '''
   check_manifest("src/backoffice/connections/clinic-db.yaml", content)
   # ManifestRefusedError: spec.connection.password: it must be the name of a Secret, in snake_case.
   # Ask for a Secret, and name it here.

The message names the field, and omits the password.

**Finding the resource of a manifest**

A manifest identifies its resource by kind and name, which :class:`ManifestIdentity` holds. Three functions look up the
resource on the platform:

- :func:`own_resource` returns the user's own resource, for example to determine whether the resource still exists.
- :func:`existing_owner` returns the owner of a resource that a new manifest would conflict with.
- :func:`resources_in_reach` returns every resource of that name in the user's account and in the Smarter account.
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
from smarter.apps.core.platform.sam.kinds import (
    SAMKinds,
    current_kind,
    kind_of_instance,
)
from smarter.lib.django.http.serializers import is_sensitive_body_key
from smarter.lib.django.validators import SmarterValidator
from smarter.lib.typing import SmarterDictType

from .const import MAXIMUM_FILE_LENGTH
from .models.app_file import MAXIMUM_PATH_LENGTH

# "src/", one of the repository's three directories, any number of subdirectories, then the file. Every name is in lower
# case and starts with a letter or a digit, which prevents path traversal.
MANIFEST_PATH = re.compile(r"^src/(?:core|backoffice|frontoffice)(?:/[a-z0-9][a-z0-9_-]*)+\.yaml$")
"""Matches the path of a manifest in an app's repository.

For example, ``src/frontoffice/llm-clients/clinic-front-desk.yaml``.
"""

SNAKE_CASE = re.compile(SmarterValidator.VALID_SNAKE_CASE)
"""Matches a valid resource name.

The pattern is used directly, rather than through :class:`~smarter.lib.django.validators.SmarterValidator`, because the
validator logs the values that it rejects, and these may be credentials.
"""

REFUSED_KINDS: dict[str, str] = {
    SAMKinds.SECRET.value: "A Secret's manifest would hold its value. Ask for the Secret by its name instead.",
    SAMKinds.AUTH_TOKEN_V2.value: "The person creates API keys in the web console.",
    SAMKinds.AUTH_TOKEN.value: "The person creates API keys in the web console.",
    SAMKinds.ACCOUNT.value: "An administrator manages accounts in the web console.",
    SAMKinds.USER.value: "An administrator manages users in the web console.",
    SAMKinds.PROMPT.value: "A Prompt is a chat session, which Smarter makes itself.",
}
"""The kinds that App Builder does not write, with the explanation that is returned to the LLM."""

CREDENTIAL_DETECTORS = [
    SAMGuardrailDetector.API_KEY.value,
    SAMGuardrailDetector.AWS_ACCESS_KEY.value,
    SAMGuardrailDetector.JWT.value,
    SAMGuardrailDetector.PRIVATE_KEY.value,
]
"""The guardrail detectors that recognize credentials by their format."""

MAXIMUM_ERRORS = 20
"""The maximum number of validation errors that are returned to the LLM at once."""


class ManifestRefusedError(Exception):
    """
    Raised when a manifest is not valid, so that App Builder cannot save it.

    The message is written for the LLM. It says which field is wrong and what the field must contain, and never includes
    a credential.

    :class:`ManifestRefusedError` extends :class:`Exception` directly.
    :class:`~smarter.common.exceptions.SmarterValueError` logs its message, and the content of a user's app is private.
    """


@dataclass(frozen=True)
class ManifestIdentity:
    """
    The kind and name that a manifest declares, by which Smarter finds the manifest's resource.

    For example, ``ManifestIdentity(kind="LLMClient", name="clinic_front_desk")``. :func:`check_manifest` returns the
    identity of a valid manifest. Instances are hashable, so the
    :mod:`~smarter.apps.frontoffice.appbuilder.architecture.plan` module uses them as dictionary keys.
    """

    kind: str
    name: str


def credential_field(value: JsonValue, path: str = "") -> Optional[str]:
    """
    Find the first credential field whose value is not the name of a Secret.

    In a manifest, the value of a field such as ``password`` or ``apiKey`` is the name of the Secret that stores the
    credential, in snake_case. Any other value is probably the credential itself.

    :param value: The manifest, or a part of it.
    :param path: The path of that part, e.g. ``spec.connection``.
    :returns: The path of the field, or None if there is none. The value is never returned.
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
    Verify that a manifest does not contain a credential.

    :param content: The manifest's text, including comments.
    :param manifest: The parsed manifest.
    :raises ManifestRefusedError: If it contains a credential. The message identifies the location, but not the value.
    """
    advice = "Ask for a Secret, and name it here."
    if detect(content, CREDENTIAL_DETECTORS):
        raise ManifestRefusedError(f"content: it holds what looks like a key or a token. {advice}")
    field = credential_field(manifest)
    if field is not None:
        raise ManifestRefusedError(f"{field}: it must be the name of a Secret, in snake_case. {advice}")


def identity_of(manifest: SmarterDictType) -> ManifestIdentity:
    """
    Return the kind and name of a manifest, provided that App Builder supports them.

    :param manifest: The parsed manifest.
    :returns: The kind and name.
    :raises ManifestRefusedError: If the kind is one of :data:`REFUSED_KINDS`, or the name is not in snake_case.
    """
    kind = manifest.get("kind")
    refusal = REFUSED_KINDS.get(str(kind))
    if refusal is not None:
        raise ManifestRefusedError(f"kind: App Builder doesn't write a {kind}. {refusal}")
    metadata = manifest.get("metadata")
    name = metadata.get("name") if isinstance(metadata, dict) else None
    # reject such a name here, because the platform would convert it to snake_case, and the project would then record a
    # name that differs from the resource's.
    if not isinstance(name, str) or SNAKE_CASE.fullmatch(name) is None:
        raise ManifestRefusedError("metadata.name: it must be in snake_case, e.g. clinic_front_desk.")
    return ManifestIdentity(kind=str(kind), name=name)


def parse(content: str) -> SmarterDictType:
    """
    Parse the text of a manifest.

    :param content: The text.
    :returns: The parsed manifest.
    :raises ManifestRefusedError: If the text is not valid YAML, or is not a single YAML mapping.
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
    Validate a manifest before it is saved in a project.

    :param path: The manifest's path in the app's repository.
    :param content: The manifest's text.
    :returns: The kind and name.
    :raises ManifestRefusedError: If the manifest is not valid. The message contains the details that the LLM needs to
        correct it.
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
    Return the resources with a manifest's name that are owned by the user's account or by the Smarter account.

    When a manifest is applied, the platform looks up an existing resource first among the user's own resources, then
    among those of the account's administrator, and finally among the platform's. This function is broader, because it
    includes the resources of every user of the account.

    :param user_profile: The user.
    :param identity: The kind and name.
    :returns: The resources, ordered by proximity: the user's own first, then those of the account, then the platform's.
        They may include resources of related kinds, because all kinds of plugin share one model, as do all kinds of
        connection.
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
        """
        Return the sort key of a resource: the user's own first, then their account's, then the Smarter account's.

        :param resource: The resource.
        :returns: 0, 1 or 2.
        """
        if resource.user_profile == user_profile:
            return 0
        return 1 if resource.user_profile.account == user_profile.account else 2

    return sorted(rows, key=distance)


def existing_owner(user_profile: UserProfile, identity: ManifestIdentity) -> Optional[UserProfile]:
    """
    Return the owner of an existing resource that conflicts with a manifest's kind and name.

    :param user_profile: The user.
    :param identity: The manifest's kind and name.
    :returns: The owner of the closest match in :func:`resources_in_reach`, or None if the name is available or
        resources of this kind have no owner.
    """
    resources = resources_in_reach(user_profile, identity)
    return resources[0].user_profile if resources else None


def own_resource(user_profile: UserProfile, identity: ManifestIdentity) -> Optional[MetaDataWithOwnershipModel]:
    """
    Return the user's own resource with a manifest's kind and name.

    :param user_profile: The user.
    :param identity: The manifest's kind and name.
    :returns: The resource, or None if the user has no such resource or resources of this kind have no owner, e.g. a
        Budget.
    """
    broker_class = Brokers.get_broker(identity.kind)
    if broker_class is None:
        return None
    model = broker_class.ORMMetaModelClass
    if not issubclass(model, MetaDataWithOwnershipModel):
        return None
    resource = model.objects.filter(user_profile=user_profile, name=identity.name).first()
    # all kinds of plugin share one model, as do all kinds of connection.
    # the manifest may use a deprecated name of its kind, e.g. Plugin for a StaticPlugin.
    if resource is None or kind_of_instance(resource) != current_kind(identity.kind):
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
