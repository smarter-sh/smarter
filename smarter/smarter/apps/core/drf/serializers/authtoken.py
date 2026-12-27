"""
The serializer of API keys, which produces the rows of the web console's API key list.

The list shows a user which keys exist, what each is for, whether it is active, and when it was last used and expires.
:class:`SmarterAuthTokenSerializer` defines what such a row contains, and just as importantly what it doesn't: neither
the digest nor any part of the token is in it, so a list that is sent to a browser never exposes a credential.

The views in :mod:`smarter.apps.core.drf.views.listview.api` use it. The API key manager, which also shows usage and
budgets, builds its responses from :mod:`smarter.apps.core.drf.api.web.contract` instead.
"""

from rest_framework import serializers

from smarter.apps.core.account.serializers import (
    MetaDataWithOwnershipModelSerializer,
    UserProfileSerializer,
)
from smarter.apps.core.drf.manifest.models.auth_token.const import (
    MANIFEST_KIND as AUTH_TOKEN_KIND,
)
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.lib.django.camel_case_serializer import (
    SmarterCamelCaseSerializer,
)

# SmarterCamelCaseSerializer is re-exported, for code that imported it from this module.
__all__ = [
    "SmarterAuthTokenSerializer",
    "SmarterCamelCaseSerializer",
]


class SmarterAuthTokenSerializer(MetaDataWithOwnershipModelSerializer):
    """
    Converts an API key into a row of the web console's list, with its owner's profile and the URL of its manifest.

    The list view creates one for the keys of each page, and the clone and rename views return the changed key in the
    same form.

    An API key has no integer id. Its primary key is the digest of its token, which must not leave the server, so ``id``
    is the key's public ``key_id``, a string. ``expires_at`` is the model's ``expiry`` under the name that the API key
    manager also uses, and is null for a key that never expires.
    """

    user_profile = UserProfileSerializer()
    # a token has no integer id: it is identified by its key_id, a UUID. DRF lets a subclass
    # replace a declared field with another kind.
    id = serializers.CharField(read_only=True)  # type: ignore[assignment]
    manifest_url = serializers.CharField(read_only=True)
    # knox's expiry, by the name that the API key manager's contract gives it.
    expires_at = serializers.DateTimeField(source="expiry", read_only=True, allow_null=True)

    # pylint: disable=missing-class-docstring
    class Meta(MetaDataWithOwnershipModelSerializer.Meta):
        model = SmarterAuthToken
        kind = AUTH_TOKEN_KIND
        fields = [
            "id",
            "hashed_id",
            "key_id",
            "created_at",
            "updated_at",
            "name",
            "user_profile",
            "description",
            "version",
            "annotations",
            "tags",
            "manifest_url",
            "ready",
            "is_active",
            "last_used_at",
            "expires_at",
            "resource_scope",
        ]
        read_only_fields = getattr(MetaDataWithOwnershipModelSerializer.Meta, "read_only_fields", []) + [
            "key_id",
            "hashed_id",
            "last_used_at",
            "ready",
            "resource_scope",
        ]
