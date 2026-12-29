"""The constant, the error class and the serializer that the parts of the LLMClient broker share."""

from rest_framework.serializers import ModelSerializer

from smarter.apps.frontoffice.llmclient.models import (
    LLMClient,
)
from smarter.lib.manifest.broker import (
    SAMBrokerError,
)

MAX_RESULTS = 1000
"""The maximum number of LLMClients that ``get`` returns."""


class SAMLLMClientBrokerError(SAMBrokerError):
    """Raised when the broker cannot convert, save, describe, delete or deploy an LLMClient."""

    @property
    def get_formatted_err_message(self):
        """The heading of this error's message."""
        return "Smarter API LLMClient Manifest Broker Error"


class LLMClientSerializer(ModelSerializer):
    """Serializer of the ``get`` command's LLMClients, with the columns that the cli lists."""

    # pylint: disable=C0115
    class Meta:
        model = LLMClient
        fields = ["name", "url", "dns_verification_status", "deployed", "created_at", "updated_at"]
