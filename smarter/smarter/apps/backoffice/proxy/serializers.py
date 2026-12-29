"""The serializer of the Proxies, for the web console's list and the cli's ``get proxies``."""

from rest_framework import serializers

from smarter.apps.core.account.serializers import MetaDataWithOwnershipModelSerializer
from smarter.lib.openai.model_quirks import (
    REASONING_EFFORT_NONE,
    TOOLS_REQUIRE_NO_REASONING_MODELS,
)

from .manifest.models.proxy.const import MANIFEST_KIND as PROXY_KIND
from .models import Proxy


class ProxySerializer(MetaDataWithOwnershipModelSerializer):
    """
    Serializer of a :class:`~smarter.apps.backoffice.proxy.models.Proxy`.

    The web console's list, which the Prompt Passthrough page reads too, and ``smarter get proxies`` use it. Every field
    is read-only. The API key is rendered as its Secret's name, never its value.
    """

    provider_name = serializers.SerializerMethodField()
    provider_default_model = serializers.SerializerMethodField()
    provider_default_model_tools_reasoning_effort = serializers.SerializerMethodField()
    api_key_secret_name = serializers.SerializerMethodField()
    upstream_url = serializers.SerializerMethodField()
    url = serializers.SerializerMethodField()
    custom_url = serializers.SerializerMethodField()
    manifest_url = serializers.SerializerMethodField()
    record_locator = serializers.SerializerMethodField()

    class Meta:
        model = Proxy
        kind = PROXY_KIND
        fields = "__all__"

    def get_fields(self):
        """
        Return the serializer's fields, all of them read-only.

        :returns: The fields, by name.
        """
        fields = super().get_fields()
        for field in fields.values():
            field.read_only = True
        return fields

    def get_provider_name(self, obj: Proxy) -> str:
        """
        Return the name of the Provider whose API the Proxy forwards to.

        :param obj: The Proxy.
        :returns: The name.
        """
        return obj.provider.name

    def get_provider_default_model(self, obj: Proxy) -> str | None:
        """
        Return the Provider's default model, for the example requests of the Prompt Passthrough page.

        :param obj: The Proxy.
        :returns: The model, or None without one.
        """
        default_model = obj.provider.default_model
        if not default_model:
            return None
        return default_model

    def get_provider_default_model_tools_reasoning_effort(self, obj: Proxy) -> str | None:
        """
        Return the ``reasoning_effort`` that a request with tools must send to the Provider's default model.

        Some of OpenAI's reasoning models accept function tools in ``v1/chat/completions`` only with the
        ``reasoning_effort`` ``none``, and older models reject the parameter altogether, so the Prompt Passthrough page
        sends it only when this field has a value. See
        :data:`~smarter.lib.openai.model_quirks.TOOLS_REQUIRE_NO_REASONING_MODELS`.

        :param obj: The Proxy.
        :returns: ``"none"`` for such a model, or else None.
        """
        default_model = obj.provider.default_model
        if default_model not in TOOLS_REQUIRE_NO_REASONING_MODELS:
            return None
        return REASONING_EFFORT_NONE

    def get_api_key_secret_name(self, obj: Proxy) -> str | None:
        """
        Return the name of the Secret whose API key is added to requests: the Proxy's, or else the Provider's.

        :param obj: The Proxy.
        :returns: The name, or None without a Secret.
        """
        return obj.secret_name

    def get_upstream_url(self, obj: Proxy) -> str:
        """
        Return the base URL of the provider's API, to which requests are forwarded.

        :param obj: The Proxy.
        :returns: The base URL.
        """
        return obj.upstream_base_url

    def get_url(self, obj: Proxy) -> str:
        """
        Return the path of the Proxy's passthrough endpoint.

        :param obj: The Proxy.
        :returns: The path, e.g. ``/api/v1/proxy/openai/``.
        """
        return obj.url

    def get_custom_url(self, obj: Proxy) -> str | None:
        """
        Return the Proxy's url on its custom domain.

        :param obj: The Proxy.
        :returns: The url, e.g. ``https://openai.llm.example.com/``, or None until a domain is verified.
        """
        return obj.custom_url

    def get_manifest_url(self, obj: Proxy) -> str:
        """
        Return the url of the Proxy's manifest page in the web console.

        :param obj: The Proxy.
        :returns: The url's path.
        """
        return obj.manifest_url

    def get_record_locator(self, obj: Proxy) -> str:
        """
        Return the Proxy's record locator, which is the resource scope of the API keys that may call only it.

        :param obj: The Proxy.
        :returns: The record locator, e.g. ``proxy-rc2x``.
        """
        return obj.record_locator


__all__ = ["ProxySerializer"]
