# pylint: disable=missing-class-docstring,W0212
"""
The Django REST Framework serializers of an LLMClient and of the rows that are linked to it.

:class:`LLMClientSerializer` serializes an LLMClient for the web console's lists, and :class:`LLMClientConfigSerializer`
for the configuration of Smarter Chat. The others serialize the links between an LLMClient and its API keys, Plugins,
Extensions and other resources.

The responses of the REST api are defined by :mod:`smarter.apps.frontoffice.llmclient.contract.models` instead.
"""

from rest_framework import serializers

from smarter.apps.backoffice.llmtool.manifest.models.common.plugin.const import (
    MANIFEST_KIND as PLUGIN_KIND,
)
from smarter.apps.backoffice.llmtool.serializers import PluginMetaSerializer
from smarter.apps.backoffice.mcpclient.manifest.models.mcpclient.const import (
    MANIFEST_KIND as MCPCLIENT_KIND,
)
from smarter.apps.backoffice.vectorsearch.manifest.models.vectorsearch.const import (
    MANIFEST_KIND as VECTORSEARCH_KIND,
)
from smarter.apps.core.account.serializers import (
    MetaDataWithOwnershipModelSerializer,
    UserProfileSerializer,
)
from smarter.apps.core.customdomain.serializers import CustomDomainSerializer
from smarter.lib.django.camel_case_serializer import (
    SmarterCamelCaseSerializer,
)
from smarter.lib.django.serializers import related_rows

from .manifest.models.llmclient.const import MANIFEST_KIND as LLMCLIENT_KIND
from .models import (
    LLMClient,
    LLMClientAPIKey,
    LLMClientExtensions,
    LLMClientGuardrails,
    LLMClientMCPClients,
    LLMClientPlugin,
    LLMClientRequests,
    LLMClientVectorsearches,
    get_cached_llmclient_tool_counts,
)


class LLMClientRequestsSerializer(serializers.ModelSerializer):
    """Serializer of the requests that an LLMClient received, without the LLMClient and the session key."""

    # pylint: disable=C0115
    class Meta:
        model = LLMClientRequests
        fields = (
            "id",
            "created_at",
            "updated_at",
            "request",
            "is_aggregation",
        )


class LLMClientConfigSerializer(serializers.ModelSerializer):
    """
    Serializer of an LLMClient in the configuration of Smarter Chat, whose keys are snake_case.

    :class:`~smarter.apps.backoffice.prompt.views.detailviews.prompt_config_view.PromptConfigView` returns it.
    """

    url_llmclient = serializers.ReadOnlyField()
    user_profile = UserProfileSerializer()
    default_system_role = serializers.SerializerMethodField()
    total_tools = serializers.SerializerMethodField()
    annotations = serializers.JSONField()

    class Meta:
        model = LLMClient
        kind = LLMCLIENT_KIND
        fields = "__all__"

    def get_fields(self):
        """
        Return the serializer's fields, each marked read-only.

        :returns: The fields, keyed by name.
        """
        fields = super().get_fields()
        for field in fields.values():
            field.read_only = True
        return fields

    def get_default_system_role(self, obj: LLMClient):
        """
        Return the LLMClient's system prompt, preceded by the current date and time.

        :param obj: The LLMClient.
        :returns: The value of ``obj.default_system_role_enhanced``.
        """
        return obj.default_system_role_enhanced

    def get_total_tools(self, obj: LLMClient) -> int:
        """
        Return the number of tools that the LLMClient offers the LLM.

        They are counted rather than serialized, and the count is cached until a tool is added or removed, because
        Smarter Chat requests its configuration on every page load.

        :param obj: The LLMClient.
        :returns: The number of Extensions, Plugins, MCPClients and Vectorsearches, as listed by
            :meth:`LLMClientSerializer.get_tools`.
        """
        return get_cached_llmclient_tool_counts(obj.id).total  # type: ignore[arg-type]


class LLMClientAPIKeySerializer(SmarterCamelCaseSerializer):
    """
    Serializer of the link between an LLMClient and an API key.

    ``api_key`` is the public ``key_id`` of the SmarterAuthToken. Its primary key is the digest of the key, which the
    api never returns.
    """

    api_key = serializers.UUIDField(source="api_key.key_id", read_only=True)

    class Meta:
        model = LLMClientAPIKey
        fields = "__all__"

    def get_fields(self):
        """
        Return the serializer's fields, each marked read-only.

        :returns: The fields, keyed by name.
        """
        fields = super().get_fields()
        for field in fields.values():
            field.read_only = True
        return fields


class LLMClientPluginSerializer(SmarterCamelCaseSerializer):
    """Serializer of the link between an LLMClient and a Plugin, with the entire Plugin."""

    plugin_meta = PluginMetaSerializer()

    class Meta:
        model = LLMClientPlugin
        fields = "__all__"

    def get_fields(self):
        """
        Return the serializer's fields, each marked read-only.

        :returns: The fields, keyed by name.
        """
        fields = super().get_fields()
        for field in fields.values():
            field.read_only = True
        return fields


class LLMClientPluginMiniSerializer(SmarterCamelCaseSerializer):
    """Serializer of the link between an LLMClient and a Plugin: the id of the link, and the Plugin's name."""

    # pylint: disable=C0115
    class Meta:
        model = LLMClientPlugin
        fields = ("id", "name")

    name = serializers.CharField(source="plugin_meta.name", read_only=True)


class LLMClientMCPClientMiniSerializer(SmarterCamelCaseSerializer):
    """Serializer of the link between an LLMClient and an MCPClient: the id of the link, and the MCPClient's name."""

    # pylint: disable=C0115
    class Meta:
        model = LLMClientMCPClients
        fields = ("id", "name")

    name = serializers.CharField(source="mcpclient.name", read_only=True)


class LLMClientVectorsearchMiniSerializer(SmarterCamelCaseSerializer):
    """Serializer of the link between an LLMClient and a Vectorsearch: the link's id, and the Vectorsearch's name."""

    # pylint: disable=C0115
    class Meta:
        model = LLMClientVectorsearches
        fields = ("id", "name")

    name = serializers.CharField(source="vectorsearch.name", read_only=True)


class LLMClientGuardrailMiniSerializer(SmarterCamelCaseSerializer):
    """Serializer of the link between an LLMClient and a Guardrail: the id of the link, and the Guardrail's name."""

    # pylint: disable=C0115
    class Meta:
        model = LLMClientGuardrails
        fields = ("id", "name")

    name = serializers.CharField(source="guardrail.name", read_only=True)


class LLMClientExtensionsSerializer(SmarterCamelCaseSerializer):
    """Serializer of the link between an LLMClient and an Extension, with the Extension's slug as its ``name``."""

    name = serializers.CharField(source="extension.slug", read_only=True)

    class Meta:
        model = LLMClientExtensions
        fields = "__all__"

    def get_fields(self):
        """
        Return the serializer's fields, each marked read-only.

        :returns: The fields, keyed by name.
        """
        fields = super().get_fields()
        for field in fields.values():
            field.read_only = True
        return fields


class LLMClientSerializer(MetaDataWithOwnershipModelSerializer):
    """
    Serializer of an LLMClient, with its owner, the resources that are linked to it, and its hosts and URLs.

    It contains every field of the model. The linked resources are nested lists, which are read from the prefetch cache
    if there is one (:func:`~smarter.lib.django.serializers.related_rows`), and the hosts and URLs are computed
    properties of the LLMClient.
    """

    # DRF lets a subclass replace a declared field with another kind; the base declares a CharField.
    hashed_id = serializers.SerializerMethodField()  # type: ignore[assignment]
    user_profile = UserProfileSerializer()
    extensions = serializers.SerializerMethodField()
    plugins = serializers.SerializerMethodField()
    mcpclients = serializers.SerializerMethodField()
    vectorsearches = serializers.SerializerMethodField()
    guardrails = serializers.SerializerMethodField()
    tools = serializers.SerializerMethodField()
    custom_domains = serializers.SerializerMethodField()
    api_keys = serializers.SerializerMethodField()
    rfc1034_compliant_name = serializers.SerializerMethodField()
    default_system_role = serializers.SerializerMethodField()
    base_api_domain = serializers.SerializerMethodField()
    base_default_host = serializers.SerializerMethodField()
    default_host = serializers.SerializerMethodField()
    default_url = serializers.SerializerMethodField()
    custom_host = serializers.SerializerMethodField()
    custom_url = serializers.SerializerMethodField()
    sandbox_host = serializers.SerializerMethodField()
    sandbox_url = serializers.SerializerMethodField()
    manifest_url = serializers.SerializerMethodField()
    hostname = serializers.SerializerMethodField()
    url = serializers.SerializerMethodField()
    url_llmclient = serializers.SerializerMethodField()
    url_chat_config = serializers.SerializerMethodField()
    url_chatapp = serializers.SerializerMethodField()
    ready = serializers.SerializerMethodField()
    is_authentication_required = serializers.SerializerMethodField()

    class Meta:
        model = LLMClient
        kind = LLMCLIENT_KIND
        fields = "__all__"

    def get_fields(self):
        """
        Return the serializer's fields, each marked read-only.

        :returns: The fields, keyed by name.
        """
        fields = super().get_fields()
        for field in fields.values():
            field.read_only = True
        return fields

    def get_extensions(self, obj: LLMClient):
        """
        Return the LLMClient's Extensions, sorted by slug.

        :param obj: The LLMClient.
        :returns: The links, serialized with :class:`LLMClientExtensionsSerializer`.
        """
        rows = related_rows(obj, "llmclientextensions_set", LLMClientExtensions, "extension")
        rows.sort(key=lambda row: row.extension.slug)
        return LLMClientExtensionsSerializer(rows, many=True).data

    def get_plugins(self, obj: LLMClient):
        """
        Return the LLMClient's Plugins.

        :param obj: The LLMClient.
        :returns: One ``{"id", "name"}`` for each link, with the id of the link.
        """
        rows = related_rows(obj, "llmclientplugin_set", LLMClientPlugin, "plugin_meta")
        return LLMClientPluginMiniSerializer(rows, many=True).data

    def get_mcpclients(self, obj: LLMClient):
        """
        Return the LLMClient's MCPClients.

        :param obj: The LLMClient.
        :returns: One ``{"id", "name"}`` for each link, with the id of the link.
        """
        rows = related_rows(obj, "llmclientmcpclients_set", LLMClientMCPClients, "mcpclient")
        return LLMClientMCPClientMiniSerializer(rows, many=True).data

    def get_vectorsearches(self, obj: LLMClient):
        """
        Return the LLMClient's Vectorsearches.

        :param obj: The LLMClient.
        :returns: One ``{"id", "name"}`` for each link, with the id of the link.
        """
        rows = related_rows(obj, "llmclientvectorsearches_set", LLMClientVectorsearches, "vectorsearch")
        return LLMClientVectorsearchMiniSerializer(rows, many=True).data

    def get_guardrails(self, obj: LLMClient):
        """
        Return the LLMClient's Guardrails.

        :param obj: The LLMClient.
        :returns: One ``{"id", "name"}`` for each link, with the id of the link.
        """
        rows = related_rows(obj, "llmclientguardrails_set", LLMClientGuardrails, "guardrail")
        return LLMClientGuardrailMiniSerializer(rows, many=True).data

    def get_tools(self, obj: LLMClient):
        """
        Return the resources whose tools the LLMClient offers the LLM.

        Guardrails are not included, because the LLM can't call them, and neither is a resource without a name.

        :param obj: The LLMClient.
        :returns: One ``{"id", "name", "kind"}`` for each Extension, Plugin, MCPClient and Vectorsearch, in that order.
            ``id`` is the id of the link, and ``kind`` is ``Extension`` or the manifest kind of the resource.
        """
        items_by_kind = (
            ("Extension", self.get_extensions(obj)),
            (PLUGIN_KIND, self.get_plugins(obj)),
            (MCPCLIENT_KIND, self.get_mcpclients(obj)),
            (VECTORSEARCH_KIND, self.get_vectorsearches(obj)),
        )
        tools = []
        for kind, items in items_by_kind:
            for item in items:
                if not item["name"]:
                    continue
                tool = {"id": item["id"], "name": item["name"], "kind": kind}
                tools.append(tool)
        return tools

    def get_custom_domains(self, obj: LLMClient):
        """
        Return the LLMClient's CustomDomain, as a list.

        :param obj: The LLMClient.
        :returns: A list that contains the serialized CustomDomain, or an empty list if there is none.
        """
        rows = [obj.custom_domain] if obj.custom_domain else []
        return CustomDomainSerializer(rows, many=True).data

    def get_api_keys(self, obj: LLMClient):
        """
        Return the links to the LLMClient's API keys.

        :param obj: The LLMClient.
        :returns: The links, serialized with :class:`LLMClientAPIKeySerializer`.
        """
        rows = related_rows(obj, "llmclientapikey_set", LLMClientAPIKey, "api_key")
        return LLMClientAPIKeySerializer(rows, many=True).data

    def get_hashed_id(self, obj: LLMClient):
        """
        Return the LLMClient's hashed id.

        :param obj: The LLMClient.
        :returns: The value of ``obj.hashed_id``.
        """
        return obj.hashed_id

    def get_rfc1034_compliant_name(self, obj: LLMClient):
        """
        Return the LLMClient's name as an RFC 1034 label, which is the first part of its hostnames.

        :param obj: The LLMClient.
        :returns: The value of ``obj.rfc1034_compliant_name``.
        """
        return obj.rfc1034_compliant_name

    def get_default_system_role(self, obj: LLMClient):
        """
        Return the LLMClient's system prompt, preceded by the current date and time.

        :param obj: The LLMClient.
        :returns: The value of ``obj.default_system_role_enhanced``.
        """
        return obj.default_system_role_enhanced

    def get_base_api_domain(self, obj: LLMClient):
        """
        Return the platform's api domain, to which the LLMClient's default hostname belongs.

        :param obj: The LLMClient.
        :returns: The value of ``obj.base_api_domain``.
        """
        return obj.base_api_domain

    def get_base_default_host(self, obj: LLMClient):
        """
        Return the part of the default hostname that follows the LLMClient's name.

        :param obj: The LLMClient.
        :returns: The value of ``obj.base_default_host``: the account number and the api domain.
        """
        return obj.base_default_host

    def get_default_host(self, obj: LLMClient):
        """
        Return the hostname at which the LLMClient is deployed on the platform's api domain.

        :param obj: The LLMClient.
        :returns: The value of ``obj.default_host``.
        """
        return obj.default_host

    def get_default_url(self, obj: LLMClient):
        """
        Return the URL at which the LLMClient is deployed on the platform's api domain.

        :param obj: The LLMClient.
        :returns: The value of ``obj.default_url``.
        """
        return obj.default_url

    def get_custom_host(self, obj: LLMClient):
        """
        Return the LLMClient's hostname on its CustomDomain.

        :param obj: The LLMClient.
        :returns: The value of ``obj.custom_host``, which is None without a verified CustomDomain.
        """
        return obj.custom_host

    def get_custom_url(self, obj: LLMClient):
        """
        Return the LLMClient's URL on its CustomDomain.

        :param obj: The LLMClient.
        :returns: The value of ``obj.custom_url``.
        """
        return obj.custom_url

    def get_sandbox_host(self, obj: LLMClient):
        """
        Return the hostname of the platform, which serves the LLMClient in sandbox mode.

        :param obj: The LLMClient.
        :returns: The value of ``obj.sandbox_host``.
        """
        return obj.sandbox_host

    def get_sandbox_url(self, obj: LLMClient):
        """
        Return the URL of the LLMClient in the web console's workbench.

        :param obj: The LLMClient.
        :returns: The value of ``obj.sandbox_url``.
        """
        return obj.sandbox_url

    def get_manifest_url(self, obj: LLMClient):
        """
        Return the URL of the LLMClient's manifest page in the web console.

        :param obj: The LLMClient.
        :returns: The value of ``obj.manifest_url``.
        """
        return obj.manifest_url

    def get_hostname(self, obj: LLMClient):
        """
        Return the hostname that currently serves the LLMClient.

        :param obj: The LLMClient.
        :returns: The value of ``obj.hostname``: the custom or default hostname of a deployed LLMClient, otherwise the
            sandbox hostname.
        """
        return obj.hostname

    def get_url(self, obj: LLMClient):
        """
        Return the URL that currently serves the LLMClient, which depends on whether it is deployed.

        :param obj: The LLMClient.
        :returns: The value of ``obj.url``.
        """
        return obj.url

    def get_url_llmclient(self, obj: LLMClient):
        """
        Return the URL to which Smarter Chat sends prompts.

        :param obj: The LLMClient.
        :returns: The value of ``obj.url_llmclient``.
        """
        return obj.url_llmclient

    def get_url_chat_config(self, obj: LLMClient):
        """
        Return the URL from which Smarter Chat reads its configuration.

        :param obj: The LLMClient.
        :returns: The value of ``obj.url_chat_config``.
        """
        return obj.url_chat_config

    def get_url_chatapp(self, obj: LLMClient):
        """
        Return the URL of the LLMClient's chat page in the workbench, which is deprecated.

        :param obj: The LLMClient.
        :returns: The value of ``obj.url_chatapp``.
        """
        return obj.url_chatapp

    def get_ready(self, obj: LLMClient):
        """
        Return whether the LLMClient can be prompted.

        :param obj: The LLMClient.
        :returns: The value of ``obj.ready``: True in sandbox mode, or if the DNS record is verified and the TLS
            certificate is issued.
        """
        return obj.ready

    def get_is_authentication_required(self, obj: LLMClient):
        """
        Return whether a request to the LLMClient requires an API key.

        :param obj: The LLMClient.
        :returns: The value of ``obj.is_authentication_required``, which is True if the LLMClient has an active API key.
        """
        return obj.is_authentication_required


__all__ = [
    "LLMClientRequestsSerializer",
    "LLMClientSerializer",
    "LLMClientConfigSerializer",
    "LLMClientAPIKeySerializer",
    "LLMClientPluginSerializer",
    "LLMClientPluginMiniSerializer",
    "LLMClientMCPClientMiniSerializer",
    "LLMClientVectorsearchMiniSerializer",
    "LLMClientGuardrailMiniSerializer",
    "LLMClientExtensionsSerializer",
]
