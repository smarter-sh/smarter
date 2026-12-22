# pylint: disable=missing-class-docstring,W0212
"""MCPClient serializers."""

from typing import Optional

from django.urls import reverse
from rest_framework import serializers

from smarter.apps.backoffice.mcpclient.contract.models import (
    MCPClientApiMCPClient,
    MCPClientApiOAuth,
)
from smarter.apps.backoffice.mcpclient.manifest.models.mcpclient.const import (
    MANIFEST_KIND as MCPCLIENT_KIND,
)
from smarter.apps.core.account.serializers import MetaDataWithOwnershipModelSerializer
from smarter.apps.core.secret.models import Secret
from smarter.lib.typing import SmarterDictType

from .models import MCPClient


class MCPClientSerializer(MetaDataWithOwnershipModelSerializer):
    """
    Serializer for the smarter.apps.backoffice.mcpclient.models.MCPClient model.

    All fields are read only. ``credentials`` is rendered as the Secret's name, never its value. ``oauth`` is
    :class:`~smarter.apps.backoffice.mcpclient.contract.models.MCPClientApiOAuth`, and ``oauth_refresh_token``, the id of a
    Secret that only Smarter uses, is left out.
    """

    credentials: "serializers.SlugRelatedField[Secret]" = serializers.SlugRelatedField(
        read_only=True, slug_field="name"
    )

    manifest_url = serializers.SerializerMethodField()
    oauth = serializers.SerializerMethodField()
    authorize_url = serializers.SerializerMethodField()
    ready = serializers.ReadOnlyField()
    rfc1034_compliant_name = serializers.ReadOnlyField()

    class Meta:
        model = MCPClient
        kind = MCPCLIENT_KIND
        exclude = ["oauth_refresh_token"]

    def get_fields(self):
        """
        Return the serializer's fields, all of them read-only.

        :returns: The fields, by name.
        """
        fields = super().get_fields()
        for field in fields.values():
            field.read_only = True
        return fields

    def get_manifest_url(self, obj: MCPClient) -> str:
        """The URL of the MCPClient's detail view, which renders its manifest."""
        # pylint: disable=C0415
        from .urls import MCPClientReverseNames

        return reverse(
            f"{MCPClientReverseNames.namespace}:{MCPClientReverseNames.detailview}", kwargs={"hashed_id": obj.hashed_id}
        )

    def get_oauth(self, obj: MCPClient) -> SmarterDictType:
        """The MCPClient's OAuth settings, and its authorization server once it is authorized, never a token."""
        oauth = MCPClientApiOAuth.of(obj)
        retval = oauth.model_dump(mode="json")
        return retval

    def get_authorize_url(self, obj: MCPClient) -> Optional[str]:
        """The console url that authorizes an oauth2 MCPClient, or None."""
        url = MCPClientApiMCPClient.authorize_url_of(obj)
        return url


__all__ = [
    "MCPClientSerializer",
]
