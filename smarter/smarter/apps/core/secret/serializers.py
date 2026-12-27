"""
Serializers: what a user may see of a stored credential, as JSON.

A person who looks through a list of credentials needs their names, owners and expiration dates. The credentials
themselves must not leave the platform, so neither serializer has a field for the value.

- :class:`SecretSerializer` is a Secret's complete metadata. The Secret list of the web console displays it, and so
  does the CLI's ``get`` command.
- :class:`SecretMiniSerializer` is a short form, for a resource that refers to a Secret, such as a Provider.

The REST API at ``/api/v1/secrets/`` uses the models in :mod:`smarter.apps.core.secret.contract.models` instead, which
are part of the API contract.
"""

from smarter.apps.core.account.serializers import (
    MetaDataWithOwnershipModelSerializer,
    UserProfileSerializer,
)

from .manifest.models.secret.const import MANIFEST_KIND as SECRET_KIND
from .models import Secret


class SecretSerializer(MetaDataWithOwnershipModelSerializer):
    """
    A Secret's metadata, as the web console's list and the CLI's ``get`` command show it.

    It never contains the value of the Secret, encrypted or not. ``Meta.fields`` lists the fields explicitly, so that
    a new field of the model is not exposed by accident.

    **Fields**

    - ``user_profile``: the owner.
    - ``ready``: whether the Secret has a value.
    - ``expires_at``: the time at which the credential expires, or null.
    - ``last_accessed``: the time at which the value was last read, or null.
    - ``manifest_url``: the page of the web console that shows the manifest.

    ``MetaDataWithOwnershipModelSerializer`` adds ``can_delete``, which requires the request in the serializer's
    context, and ``detail_url``.

    **Example**

    .. code-block:: python

        from smarter.apps.core.secret.serializers import SecretSerializer

        data = SecretSerializer(secret, context={"request": request}).data
    """

    user_profile = UserProfileSerializer()

    # pylint: disable=missing-class-docstring
    class Meta(MetaDataWithOwnershipModelSerializer.Meta):
        model = Secret
        kind = SECRET_KIND
        fields = [
            "id",
            "created_at",
            "updated_at",
            "name",
            "user_profile",
            "description",
            "version",
            "annotations",
            "sharing",
            "tags",
            "manifest_url",
            "ready",
            "expires_at",
            "last_accessed",
        ]
        read_only_fields = getattr(MetaDataWithOwnershipModelSerializer.Meta, "read_only_fields", []) + [
            "last_accessed",
            "expires_at",
            "manifest_url",
            "ready",
        ]


class SecretMiniSerializer(MetaDataWithOwnershipModelSerializer):
    """
    A short form of a Secret, for the data of a resource that refers to one.

    The Provider serializer uses it for ``api_key``, so that the web console can show the name of the Secret and link
    to it. It contains the Secret's ``id``, ``name``, ``manifest_url`` and ``ready``, with the ``can_delete`` and
    ``detail_url`` that the base class adds. Every field is read-only, and the value is never included.
    """

    # pylint: disable=missing-class-docstring
    class Meta(MetaDataWithOwnershipModelSerializer.Meta):
        model = Secret
        kind = SECRET_KIND
        fields = ["id", "name", "manifest_url", "ready"]
        read_only_fields = getattr(MetaDataWithOwnershipModelSerializer.Meta, "read_only_fields", []) + [
            "id",
            "name",
            "manifest_url",
            "ready",
        ]
