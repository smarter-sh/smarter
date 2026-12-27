"""
What the REST API returns about a Secret: everything about the credential except the credential.

A program that manages a platform needs to know that a Provider's API key exists, who owns it and when it expires. It
has no need for the key. The models in this module are the promise that the API keeps to such programs: the names and
types of the fields that a response contains, and the absence of any field for the value.

**What it provides**

- :class:`SecretApiSecret` is a complete Secret, the response of ``/api/v1/secrets/``.
- :class:`SecretApiSecretRef` is a short form, for the response of another resource that uses the Secret, such as a
  Provider.
- :data:`SECRET_API_MODELS` lists the models from which the Smarter API's OpenAPI document is generated.

**Compatibility**

Clients already read these responses, so a field must not be removed or renamed. :class:`SecretApiSecret` has the same
fields as :class:`smarter.apps.core.secret.serializers.SecretSerializer`, which returned the response before the API
was modeled. One value changed: ``canDelete`` is computed for the user who makes the request. The serializer was
called without a request, so it was always false.
"""

from datetime import datetime
from typing import TYPE_CHECKING, Optional

from pydantic import Field

from smarter.apps.core.account.contract.models import (
    AccountApiModel,
    AccountApiUserProfile,
    MetaDataApiAnnotations,
)
from smarter.apps.core.account.serializers import user_can_delete
from smarter.lib.manifest.enum import SAMSharing

if TYPE_CHECKING:
    from smarter.apps.core.secret.models import Secret


class SecretApiSecret(AccountApiModel):
    """
    A credential that Smarter stores, such as an LLM provider's API key or a database password, without its value.

    ``GET /api/v1/secrets/`` returns a list of them, and ``GET /api/v1/secrets/{id}/`` returns one. A client uses it
    to keep an inventory: which credentials exist, who owns them, which are about to expire, and which are no longer
    used. No response of the API contains the value.

    **Fields**

    - ``id`` and ``name``: the number that identifies the Secret in the API's URLs, and the name by which manifests
      refer to it.
    - ``userProfile``: the owner, i.e. a user and the account to which the Secret belongs.
    - ``description``, ``version``, ``tags`` and ``annotations``: what the owner wrote about the Secret.
    - ``sharing``: ``private`` or ``shared``. The administrators of the owner's account may manage a shared Secret.
      For any other user, a shared Secret is as invisible as a private one.
    - ``ready``: whether the Secret has a stored value. The value isn't tested, so it may still be one that the other
      system no longer accepts.
    - ``expiresAt``: when the credential expires, or null if it has no expiration date.
    - ``lastAccessed``: when the value was last read, or null. Some of the platform's own reads aren't recorded.
    - ``canDelete``: whether the user who made the request may delete the Secret now. It is false while another
      resource uses the Secret.
    - ``manifestUrl`` and ``detailUrl``: the Secret's manifest page in the web console, and the resource's detail.
    - ``createdAt`` and ``updatedAt``: when the Secret was created, and when it was last saved.
    """

    id: int = Field(..., description="The row's primary key.")
    created_at: Optional[datetime] = Field(None, description="TimestampedModel.created_at.")
    updated_at: Optional[datetime] = Field(None, description="TimestampedModel.updated_at.")
    name: str = Field(..., description="MetaDataModel.name, in snake_case, e.g. openai_api_key.")
    user_profile: AccountApiUserProfile = Field(..., description="The Secret's owner.")
    description: Optional[str] = Field(None, description="MetaDataModel.description.")
    version: Optional[str] = Field(None, description="MetaDataModel.version, e.g. 1.0.0.")
    annotations: MetaDataApiAnnotations = Field(None, description="MetaDataModel.annotations.")
    sharing: SAMSharing = Field(..., description="MetaDataWithOwnershipModel.sharing: who may see it.")
    tags: list[str] = Field(default_factory=list, description="MetaDataModel.tags, by name.")
    manifest_url: Optional[str] = Field(None, description="The url of the Secret's manifest in the web console.")
    detail_url: Optional[str] = Field(
        None,
        description="The url of the Secret's detail in the web console: its manifest, the resources that it uses, "
        "and those that use it.",
    )
    ready: bool = Field(..., description="Whether the Secret has a value that can be decrypted.")
    expires_at: Optional[datetime] = Field(None, description="When the Secret expires, if it does.")
    last_accessed: Optional[datetime] = Field(None, description="When the platform last read its value.")
    can_delete: bool = Field(
        ..., description="Whether the requesting user may delete the Secret now: they own it, and nothing uses it."
    )

    @classmethod
    def from_model(cls, secret: "Secret", user: object = None) -> "SecretApiSecret":
        """
        Build the API's model of a Secret.

        :param secret: The Secret, whose ``user_profile`` should be fetched with it.
        :param user: The user who makes the request, for ``can_delete``. None may delete nothing.
        :returns: The model.
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.backoffice.console.console_pages import resource_detail_url
        from smarter.apps.core.secret.manifest.models.secret.const import (
            MANIFEST_KIND as SECRET_KIND,
        )

        return cls(
            id=secret.pk,
            created_at=secret.created_at,
            updated_at=secret.updated_at,
            name=secret.name,
            user_profile=AccountApiUserProfile.from_model(secret.user_profile),
            description=secret.description,
            version=secret.version,
            annotations=secret.annotations,
            sharing=secret.sharing,  # type: ignore[arg-type]
            tags=[tag.name for tag in secret.tags.all()],
            manifest_url=secret.manifest_url,
            detail_url=resource_detail_url(SECRET_KIND, secret.record_locator),
            ready=secret.ready,
            expires_at=secret.expires_at,
            last_accessed=secret.last_accessed,
            can_delete=user_can_delete(secret, SECRET_KIND, user),
        )


class SecretApiSecretRef(AccountApiModel):
    """
    The credential that another resource uses, by name: for example, the API key of a Provider.

    A Provider needs an API key to call its LLM, and a client that reads the Provider wants to know which one it uses.
    The response of the Provider contains this reference as ``apiKey``. It identifies the Secret, and says whether
    there is a problem with it, without revealing the value.

    **Fields**

    - ``id`` and ``name``: which Secret it is. ``GET /api/v1/secrets/{id}/`` returns all of its metadata.
    - ``ready``: whether the Secret has a stored value.
    - ``canDelete``: whether the user who made the request may delete the Secret now. It is normally false, because
      the resource that contains the reference uses the Secret.
    - ``manifestUrl`` and ``detailUrl``: the Secret's manifest page in the web console, and the resource's detail.
    """

    id: int = Field(..., description="The Secret's primary key.")
    name: str = Field(..., description="The Secret's name.")
    manifest_url: Optional[str] = Field(None, description="The url of the Secret's manifest in the web console.")
    detail_url: Optional[str] = Field(
        None,
        description="The url of the Secret's detail in the web console: its manifest, the resources that it uses, "
        "and those that use it.",
    )
    ready: bool = Field(..., description="Whether the Secret has a value that can be decrypted.")
    can_delete: bool = Field(..., description="Whether the requesting user may delete the Secret now.")

    @classmethod
    def from_model(cls, secret: "Secret", user: object = None) -> "SecretApiSecretRef":
        """
        Build the API's reference to a Secret.

        :param secret: The Secret.
        :param user: The user who makes the request, for ``can_delete``. None may delete nothing.
        :returns: The model.
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.backoffice.console.console_pages import resource_detail_url
        from smarter.apps.core.secret.manifest.models.secret.const import (
            MANIFEST_KIND as SECRET_KIND,
        )

        return cls(
            id=secret.pk,
            name=secret.name,
            manifest_url=secret.manifest_url,
            detail_url=resource_detail_url(SECRET_KIND, secret.record_locator),
            ready=secret.ready,
            can_delete=user_can_delete(secret, SECRET_KIND, user),
        )


SECRET_API_MODELS = (SecretApiSecret,)
"""The models whose JSON Schemas are included in the Smarter API's OpenAPI document."""

__all__ = ["SECRET_API_MODELS", "SecretApiSecret", "SecretApiSecretRef"]
