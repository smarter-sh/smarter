# pylint: disable=missing-class-docstring,W0212
"""
The serializer of an MCPClient for the web console and the ``get`` command of the cli.

The REST api at ``/api/v1/mcpclients/`` builds its responses from the Pydantic models of
:mod:`smarter.apps.backoffice.mcpclient.contract.models` instead, which have the same fields.
"""

from typing import Optional

from django.urls import reverse
from rest_framework import serializers

from smarter.apps.core.account.serializers import MetaDataWithOwnershipModelSerializer
from smarter.apps.core.secret.models import Secret
from smarter.lib.typing import SmarterDictType

from .contract.models import (
    MCPClientApiMCPClient,
    MCPClientApiOAuth,
)
from .manifest.models.mcpclient.const import MANIFEST_KIND as MCPCLIENT_KIND
from .models import MCPClient


class MCPClientSerializer(MetaDataWithOwnershipModelSerializer):
    """
    Serialize an MCPClient, read-only.

    All fields are read only. ``credentials`` is rendered as the Secret's name, never its value. ``oauth`` is
    :class:`~smarter.apps.backoffice.mcpclient.contract.models.MCPClientApiOAuth`, and ``oauth_refresh_token``, the id
    of a Secret that only Smarter uses, is left out.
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
        """
        Return the url of the MCPClient's manifest page in the web console.

        :param obj: The MCPClient.
        :returns: The path, with the MCPClient's hashed id.
        """
        # pylint: disable=C0415
        from .urls import MCPClientReverseNames

        return reverse(
            f"{MCPClientReverseNames.namespace}:{MCPClientReverseNames.detailview}", kwargs={"hashed_id": obj.hashed_id}
        )

    def get_oauth(self, obj: MCPClient) -> SmarterDictType:
        """
        Return the MCPClient's OAuth settings, and its authorization server once it is authorized, never a token.

        :param obj: The MCPClient.
        :returns: The JSON of an :class:`~smarter.apps.backoffice.mcpclient.contract.models.MCPClientApiOAuth`.
        """
        oauth = MCPClientApiOAuth.of(obj)
        retval = oauth.model_dump(mode="json")
        return retval

    def get_authorize_url(self, obj: MCPClient) -> Optional[str]:
        """
        Return the console url that authorizes an oauth2 MCPClient.

        :param obj: The MCPClient.
        :returns: The url, or None for any other ``authType``.
        """
        url = MCPClientApiMCPClient.authorize_url_of(obj)
        return url


__all__ = [
    "MCPClientSerializer",
]
