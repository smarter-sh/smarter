"""The constants, the error class and the serializer that the LLMClient broker's modules share."""

from rest_framework.serializers import ModelSerializer

from smarter.apps.frontoffice.llmclient.models import (
    LLMClient,
)
from smarter.lib.manifest.broker import (
    SAMBrokerError,
)

MAX_RESULTS = 1000


class SAMLLMClientBrokerError(SAMBrokerError):
    """Base exception for Smarter API LLMClient Broker handling."""

    @property
    def get_formatted_err_message(self):
        """Return the error message prefix for LLMClient broker errors."""
        return "Smarter API LLMClient Manifest Broker Error"


class LLMClientSerializer(ModelSerializer):
    """Django ORM model serializer for get()."""

    # pylint: disable=C0115
    class Meta:
        model = LLMClient
        fields = ["name", "url", "dns_verification_status", "deployed", "created_at", "updated_at"]
