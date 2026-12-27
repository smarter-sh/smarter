"""
The manifest's models: the Pydantic base classes of a Smarter Application Manifest (SAM) and its sections.

Every manifest has the same outer structure, whatever its kind: an ``apiVersion``, a ``kind``, ``metadata``, a ``spec``
and a read-only ``status``. The classes in this module define that structure and the rules that all kinds share, such
as what a valid name is. Each kind inherits them, and adds its own fields, mostly to the ``spec``.

**What it provides**

- **The document**: :class:`AbstractSAMBase`, the whole manifest.
- **Its sections**: :class:`AbstractSAMMetadataBase`, :class:`AbstractSAMSpecBase` and :class:`AbstractSAMStatusBase`.
  :class:`AbstractSAMOwnedSpecBase` is the spec of a kind whose resources can be shared, and :class:`SAMDependency` is
  an item of the status.
- **The common base**: :class:`SmarterBasePydanticModel`, from which all of them inherit. Its instances are immutable.
- **Client manifests**: :func:`client_manifest_validation` and :func:`is_client_manifest`, which tell a validator
  whether the manifest came from a client.

**How it works**

For example, a user applies the manifest of a Guardrail:

1. The kind's broker, a subclass of :class:`~smarter.apps.core.manifest.broker.AbstractBroker`, passes the parsed YAML
   to ``SAMGuardrail.model_validate()``. ``SAMGuardrail`` is the Guardrail's subclass of :class:`AbstractSAMBase`.
2. The validators in this module check the ``apiVersion`` and the ``metadata``. They convert a name such as
   ``My Guardrail`` to ``my_guardrail``, and the annotations to a map of strings. The Guardrail's own model checks the
   ``spec``.
3. If a value is invalid, a validator raises :class:`~smarter.lib.manifest.exceptions.SAMValidationError`, or Pydantic
   its own ``ValidationError``, and the client receives the message as its error.

``describe`` works in the opposite direction. The broker builds the same model from the database, with a ``status``, and
returns it as the manifest.
"""

import abc
import datetime
import re
from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import List, Optional

from django.utils.text import slugify
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PrivateAttr,
    field_validator,
    model_validator,
)

from smarter.apps.core.account.models import (
    User,
    UserProfile,
    get_resolved_user,
    is_authenticated_user,
)
from smarter.apps.core.annotation.validation import (
    SmarterAnnotationError,
    normalize_annotations,
)
from smarter.common.api import SmarterApiVersions
from smarter.common.mixins import SmarterHelperMixin
from smarter.common.utils import to_snake_case
from smarter.lib import logging
from smarter.lib.django.validators import SmarterValidator
from smarter.lib.manifest.enum import SAMSharing
from smarter.lib.manifest.exceptions import SAMValidationError

logger = logging.getSmarterLogger(__name__)

_CLIENT_MANIFEST: ContextVar[bool] = ContextVar("smarter_client_manifest", default=False)


@contextmanager
def client_manifest_validation() -> Generator[None]:
    """
    Validate a manifest that a client sent, as opposed to one that Smarter built from its database.

    Some validators check something outside the manifest, for example that an image's URL responds. Those checks are
    appropriate when a client applies or validates a manifest, but describing an existing resource must never depend on
    the network. The validators therefore run them only inside this context, which :func:`is_client_manifest` detects.

    The state is a context variable rather than Pydantic's validation context, because :class:`SmarterBasePydanticModel`
    overrides ``__init__``, through which Pydantic validates nested models without the validation context.

    .. code-block:: python

        with client_manifest_validation():
            spec = SAMLLMClientSpec(**manifest["spec"])
    """
    token = _CLIENT_MANIFEST.set(True)
    try:
        yield
    finally:
        _CLIENT_MANIFEST.reset(token)


def is_client_manifest() -> bool:
    """
    Return whether the manifest that is being validated was sent by a client.

    :returns: True inside :func:`client_manifest_validation`.
    """
    return _CLIENT_MANIFEST.get()


class SmarterBasePydanticModel(BaseModel, SmarterHelperMixin):
    """
    The base class of every model in a manifest: the manifest itself, and each of its sections.

    An instance is created when Smarter validates a client's manifest, or builds one from the database to describe a
    resource. It gives every model the same behavior:

    - **Models are immutable.** To change one, create a copy.
    - **An empty value is null.** The strings ``"None"`` and ``""`` are replaced by null before validation, in each
      field.
    - **A model can have an owner.** ``user`` and ``user_profile`` may be passed when a model is created. They are not
      fields, so they never appear in a manifest or in its JSON Schema.
    """

    _user: Optional[User] = PrivateAttr(default=None)
    _user_profile: Optional[UserProfile] = PrivateAttr(default=None)

    model_config = ConfigDict(
        from_attributes=True,  # allow model to be initialized from class attributes
        arbitrary_types_allowed=True,  # allow Field attributed to be created from custom class types
        frozen=True,  # models are read-only
    )

    def __init__(self, **data):
        """
        Initialize the model, with an optional owner that is kept in private attributes.

        :param data: The model's fields, and optionally ``user_profile`` or ``user``, which are not fields. A user
            profile sets both :attr:`user_profile` and :attr:`user`. A user without a user profile sets them only if the
            user is authenticated, from the user's cached user profile.
        """
        user_profile = data.pop("user_profile", None)
        user = data.pop("user", None)
        super().__init__(**data)
        if isinstance(user_profile, UserProfile):
            self._user_profile = user_profile
            self._user = user_profile.user
        elif user is not None:
            user = get_resolved_user(user)
            if is_authenticated_user(user):  # type: ignore
                self._user_profile = UserProfile.get_cached_object(user=user)  # type: ignore
                if isinstance(self._user_profile, UserProfile):
                    self._user = self._user_profile.user

    @model_validator(mode="before")
    @classmethod
    def coerce_none_strings(cls, data):
        """
        Replace the strings ``"None"`` and ``""`` with None in the raw input, before validation.

        :param data: The raw input; only a dict is changed, in place.
        :returns: The input.
        """
        if isinstance(data, dict):
            for k, v in data.items():
                if v in ("None", ""):
                    data[k] = None
        return data

    @property
    def user(self) -> Optional[User]:
        """
        The owner's user, or None if the model was created without an owner.

        :returns: The user of :attr:`user_profile`.
        """
        return self._user

    @property
    def user_profile(self) -> Optional[UserProfile]:
        """
        The owner's user profile, or None if the model was created without an owner.

        :returns: The user profile that was passed when the model was created, or the one of the authenticated user.
        """
        return self._user_profile


class AbstractSAMMetadataBase(SmarterBasePydanticModel, abc.ABC):
    """
    The ``metadata`` of a manifest: what identifies and describes the resource, whatever its kind.

    Every manifest that a client applies has this section, and ``describe`` returns it. The name identifies the resource
    among those of its kind and owner, so applying a manifest with a new name creates another resource instead of
    renaming the first one. Most kinds use these fields unchanged.

    A name that is not in snake case is converted rather than rejected. For example, ``My Guardrail`` becomes
    ``my_guardrail``, which is the name to use afterwards.

    **Fields**

    - ``name``: at most 50 characters, in snake case.
    - ``description``: the purpose of the resource. A blank one becomes null.
    - ``version``: the author's own version of the manifest, e.g. ``1.0.0``. Smarter requires a semantic version, but
      does not compare versions.
    - ``tags``: labels for categorizing and finding resources.
    - ``annotations``: key-value pairs that integrations attach to the resource, e.g. ``acme.com/crm-account-id``.
    """

    name: str = Field(
        ..., description="The name of the resource, in snake case, e.g. support_bot. At most 50 characters."
    )
    description: Optional[str] = Field(..., description="The purpose of the resource, in fewer than 255 characters.")
    version: Optional[str] = Field(
        ..., description="The author's own version of the manifest, as a semantic version, e.g. 0.1.0."
    )
    tags: Optional[List[str]] = Field(
        default_factory=list,
        description="Labels for categorizing and finding resources. Example: ['support', 'english'].",
    )
    annotations: Optional[dict[str, str]] = Field(
        default_factory=dict,
        description=(
            "Annotations, as in Kubernetes: a map of keys to string values that clients and integrations "
            "attach to a resource for their own purposes, e.g. to associate it with a resource in another "
            "system. A key is an optional DNS-subdomain prefix that names its owner, then a slash and a "
            "name of one or more slash-separated segments, e.g. 'acme.com/crm-account-id'. The prefix "
            "'smarter.sh' and its subdomains are reserved for the Smarter Project. Values are strings: "
            "unquoted YAML scalars such as true, 42 or dates are converted to strings, and structured data "
            "belongs in a JSON string. All annotations together are limited to 256 KiB. The list of "
            "one-key maps of older manifests, e.g. [{'acme.com/crm-account-id': 'A-10042'}], is also accepted."
        ),
        examples=[{"acme.com/crm-account-id": "A-10042", "smarter.sh/llmclient/use-case": "customer support"}],
    )

    @field_validator("name")
    @classmethod
    def validate_name(cls, v) -> str:
        """
        Validate the ``name``, and convert it to snake case if necessary.

        A name that is not URL-friendly, or not in snake case, is converted, and a warning is logged.

        :param v: The name.
        :returns: The name, converted if necessary.
        :raises smarter.lib.manifest.exceptions.SAMValidationError: If the value is not a string, is empty, is longer
            than 50 characters, or contains characters that cannot be made URL-friendly.
        """
        if not isinstance(v, str):
            raise SAMValidationError(f"Manifest 'name' must be a string, got {type(v)}.")
        v = v.strip()
        if v == "":
            raise SAMValidationError("Missing required key name")
        if len(v) > 50:
            raise SAMValidationError("Name must be less than 50 characters")
        if not re.match(SmarterValidator.VALID_CLEAN_STRING_WITH_SPACES, v):
            raise SAMValidationError(
                f"Invalid name: {v}. Ensure that you do not include characters that are not URL friendly."
            )
        slugified = str(slugify(v, allow_unicode=False)).replace("-", "_")
        if slugified != v:
            logger.warning(
                "'%s' is not URL-friendly. Converting to URL-friendly format: %s. Please use URL-friendly characters for names.",
                v,
                slugified,
            )
            v = slugified
        if not SmarterValidator.is_valid_snake_case(v):
            snake_case_name = to_snake_case(v)
            logger.warning(
                "'%s' is not in snake_case. Converting to snake_case: %s. Please use snake_case for names.",
                v,
                snake_case_name,
            )
            v = snake_case_name
        # Final guarantee: always return a string
        if not isinstance(v, str):
            raise SAMValidationError(f"Manifest 'name' must be a string after processing, got {type(v)}.")
        return v

    @field_validator("description")
    @classmethod
    def validate_description(cls, v) -> Optional[str]:
        """
        Strip the whitespace around the ``description``.

        :param v: The description.
        :returns: The stripped description, or None if it is missing, blank, or not a string. None of these is an error.
        """
        if not isinstance(v, str):
            return None
        description = v.strip()
        if description == "":
            return None
        return description

    @field_validator("version")
    @classmethod
    def validate_version(cls, v) -> Optional[str]:
        """
        Validate that the ``version`` is a semantic version, e.g. ``1.0.0-alpha``.

        :param v: The version.
        :returns: The version, or None if it is missing or empty, which is not an error.
        :raises smarter.lib.manifest.exceptions.SAMValidationError: If the value is not a semantic version.
        """
        if v in [None, ""]:
            return None
        if not re.match(SmarterValidator.VALID_SEMANTIC_VERSION, v):
            raise SAMValidationError(
                f"Invalid semantic version. Expected semantic version (ie '1.0.0-alpha') but got {v}"
            )
        return v

    @field_validator("tags")
    @classmethod
    def validate_tags(cls, v) -> Optional[List[str]]:
        """
        Validate that each of the ``tags`` contains only URL-friendly characters.

        :param v: The tags.
        :returns: The tags, as strings without surrounding whitespace, or None if there are none.
        :raises smarter.lib.manifest.exceptions.SAMValidationError: If a tag contains other characters.
        """
        if v is None:
            return v
        if isinstance(v, list):
            v = [str(tag).strip() for tag in v]
            for tag in v:
                if not re.match(SmarterValidator.VALID_CLEAN_STRING_WITH_SPACES, tag):
                    raise SAMValidationError(
                        f"Invalid tag: {tag}. Ensure that you do not include characters that are not URL friendly."
                    )
        return v

    @field_validator("annotations", mode="before")
    @classmethod
    def normalize_annotations(cls, v) -> Optional[dict[str, str]]:
        """
        Validate the ``annotations``, and convert them to a map of strings to strings.

        The value may be a map, the list of one-key maps of older manifests, or either of them as a JSON string. See
        :func:`smarter.apps.core.annotation.validation.normalize_annotations`.

        :param v: The annotations.
        :returns: The annotations, or None if there are none.
        :raises smarter.lib.manifest.exceptions.SAMValidationError: If a key or a value is invalid.
        """
        if v is None:
            return v
        try:
            return normalize_annotations(v)
        except SmarterAnnotationError as e:
            raise SAMValidationError(str(e)) from e


class AbstractSAMSpecBase(SmarterBasePydanticModel, abc.ABC):
    """
    The ``spec`` of a manifest: the state that the author wants the resource to have.

    Each kind has its own subclass with the fields that configure it, such as the ``strategy`` of a Guardrail. The base
    class defines no fields. ``apply`` makes the resource match the spec, and ``describe`` returns the resource's
    current configuration in the same form, so the result can be applied again.

    A kind whose resources can be shared inherits ``AbstractSAMOwnedSpecBase`` instead.
    """


class AbstractSAMOwnedSpecBase(AbstractSAMSpecBase, abc.ABC):
    """
    The ``spec`` of a resource that belongs to a user, who may share it with others.

    It adds ``sharing`` to the spec, and is the base class for the kinds whose resources other people may use, such as a
    Guardrail or an LLMClient.

    **Fields**

    - ``sharing``: ``private`` or ``shared``. Applying a manifest without it makes the resource private, even if the
      resource was shared before. The resources of the Smarter account are the exception, whose default is ``shared``.
    """

    sharing: Optional[SAMSharing] = Field(
        default=None,
        description=(
            "Who may see the resource: private or shared. A private resource is visible to its owner only, not "
            "even to the admins of the owner's account. A shared resource is also visible to the members of the "
            "owner's account, and of the accounts that it shares its resources with. Optional. The default is "
            "private, so applying a manifest without it makes the resource private. Only the Smarter account's "
            "own resources default to shared. Example: shared."
        ),
    )


class SAMDependency(SmarterBasePydanticModel):
    """
    A reference to a dependent resource, in the ``status.dependencies`` of a manifest.

    A resource can't be deleted while other resources refer to it. ``status.dependencies`` lists them. For example, if
    the LLMClient ``support_bot`` lists the Guardrail ``pii_redactor`` in its ``spec.guardrails``, then ``describe``
    returns the Guardrail with the dependency ``{"kind": "LLMClient", "name": "support_bot"}``. To delete the Guardrail,
    first remove it from the LLMClient's manifest, or delete the LLMClient.

    The list contains only the resources that the caller may read. A deletion can therefore fail although the list is
    empty, because a resource in another account refers to this one.

    **Fields**

    - ``kind``: the dependent resource's SAM kind.
    - ``name``: the dependent resource's name.
    """

    kind: str = Field(
        ...,
        description="The dependent resource's SAM kind, e.g. LLMClient. Read only.",
    )

    name: str = Field(
        ...,
        description="The dependent resource's name, e.g. support_bot. Read only.",
    )


class AbstractSAMStatusBase(SmarterBasePydanticModel, abc.ABC):
    """
    The ``status`` of a manifest: what Smarter reports about an existing resource.

    ``describe`` returns it, and it is read-only: a ``status`` in a manifest that a client applies is ignored. Each kind
    has its own subclass, which adds what is particular to it, such as the events of a Guardrail.

    **Fields**

    - ``recordLocator``: the resource's identifier across Smarter's reports and logs.
    - ``created`` and ``modified``: when the resource was created, and when it last changed.
    - ``dependencies``: the resources that refer to this one, which prevent its deletion. See ``SAMDependency``.
    """

    recordLocator: str = Field(
        ...,
        description="The resource's unique identifier in Smarter's reports and logs. Read only.",
    )

    created: datetime.datetime = Field(
        ...,
        description="When the resource was created. Read only.",
    )

    modified: datetime.datetime = Field(
        ...,
        description="When the resource was last changed. Read only.",
    )

    dependencies: Optional[List[SAMDependency]] = Field(
        default=None,
        description=(
            "The resources that refer to this one. It can't be deleted until each of them is "
            "deleted, or no longer refers to it. Lists only the resources that you can read. Read only."
        ),
    )


class AbstractSAMBase(SmarterBasePydanticModel, abc.ABC):
    """
    A Smarter Application Manifest (SAM): the declaration of one resource, such as an LLMClient or a Secret.

    A user writes a manifest as YAML and applies it with ``smarter apply``, and ``smarter describe`` returns the
    manifest of an existing resource. Each kind has its own subclass, with the ``metadata``, ``spec`` and ``status`` of
    that kind. For example:

    .. code-block:: yaml

        apiVersion: smarter.sh/v1
        kind: Guardrail
        metadata:
          name: redact_card_numbers
          description: Redacts credit card numbers from the user's message.
          version: 1.0.0
        spec:
          config:
            stage: input
            ...

    **Fields**

    - ``apiVersion``: the version of the manifest's format, ``smarter.sh/v1``.
    - ``kind``: the kind of resource, e.g. ``Guardrail``.
    - ``metadata``: the resource's name, description, version, tags and annotations.
    - ``spec``: the configuration that the author wants.
    - ``status``: what Smarter reports about the resource. It is read-only, and absent from a manifest that is applied.
    """

    apiVersion: str = Field(
        ...,
        description="The version of the manifest's format: smarter.sh/v1.",
    )
    kind: str = Field(
        ...,
        description="The kind of resource that the manifest declares.",
    )
    metadata: AbstractSAMMetadataBase = Field(
        ..., description="The name, description, version, tags and annotations of the resource."
    )
    spec: AbstractSAMSpecBase = Field(..., description="The settings of the resource.")
    status: Optional[AbstractSAMStatusBase] = Field(
        default=None,
        description="What Smarter reports about the resource. Read only: it is ignored when a manifest is applied.",
    )

    @field_validator("apiVersion")
    @classmethod
    def validate_apiVersion(cls, v) -> str:
        """
        Validate that the ``apiVersion`` is one that Smarter supports.

        :param v: The API version.
        :returns: The API version.
        :raises smarter.lib.manifest.exceptions.SAMValidationError: If the value is missing, or is not in
            ``SmarterApiVersions``.
        """
        if v in [None, ""]:
            raise SAMValidationError("Missing required manifest key: apiVersion")
        if v not in SmarterApiVersions.all():
            raise SAMValidationError(f"Invalid version. Must be one of {SmarterApiVersions.all()} but got {v}")
        return v

    @field_validator("metadata")
    @classmethod
    def validate_metadata(cls, v) -> AbstractSAMMetadataBase:
        """
        Ensure that the ``metadata`` is a model.

        :param v: The metadata, as a model or a dict.
        :returns: The metadata, as an :class:`AbstractSAMMetadataBase`.
        """
        if isinstance(v, dict):
            return AbstractSAMMetadataBase(**v)
        return v

    def __str__(self) -> str:
        """
        Return the class, ``apiVersion`` and ``kind`` of the manifest.

        :returns: The text.
        """
        return f"{self.formatted_class_name}(apiVersion={self.apiVersion}, kind={self.kind})"
