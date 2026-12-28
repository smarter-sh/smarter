# pylint: disable=missing-class-docstring,W0212
"""
Django REST framework serializers of the guardrail app's models.

- :class:`GuardrailSerializer`: a guardrail, for the web console's list and the cli's ``get`` command;
- :class:`GuardrailEventSerializer`: an event, without what the guardrail's owner may not see.
"""

from typing import TYPE_CHECKING

from django.urls import reverse
from rest_framework import serializers

from smarter.apps.core.account.serializers import MetaDataWithOwnershipModelSerializer

from .manifest.models.guardrail.const import MANIFEST_KIND as GUARDRAIL_KIND
from .models import Guardrail, GuardrailEvent

if TYPE_CHECKING:
    from smarter.apps.backoffice.proxy.models import Proxy
    from smarter.apps.frontoffice.llmclient.models import LLMClient


class GuardrailSerializer(MetaDataWithOwnershipModelSerializer):
    """Serializer for the smarter.apps.backoffice.guardrail.models.Guardrail model.

    All fields are read only.
    """

    manifest_url = serializers.SerializerMethodField()
    ready = serializers.ReadOnlyField()
    rfc1034_compliant_name = serializers.ReadOnlyField()

    class Meta:
        model = Guardrail
        kind = GUARDRAIL_KIND
        fields = "__all__"

    def get_fields(self):
        """
        Return the serializer's fields, all made read-only.

        :returns: The fields, by name.
        """
        fields = super().get_fields()
        for field in fields.values():
            field.read_only = True
        return fields

    def get_manifest_url(self, obj: Guardrail) -> str:
        """
        Return the url of the Guardrail's manifest page in the web console.

        :param obj: The Guardrail.
        :returns: The url's path, e.g. ``/guardrail/guardrails/rMTAwx/``.
        """
        # pylint: disable=C0415
        from .urls import GuardrailReverseNames

        return reverse(
            f"{GuardrailReverseNames.namespace}:{GuardrailReverseNames.detailview}", kwargs={"hashed_id": obj.hashed_id}
        )


class GuardrailEventSerializer(serializers.ModelSerializer):
    """Serializer for the smarter.apps.backoffice.guardrail.models.GuardrailEvent model.

    Only ``reviewed`` is writable. The account and API key of a Proxy's caller are left out: the guardrail's owner
    may be another account than the caller's. So are who reviewed the event, and when, which the reports show
    (:mod:`smarter.apps.backoffice.guardrail.reports.events`).
    """

    llmclient: "serializers.SlugRelatedField[LLMClient]" = serializers.SlugRelatedField(
        read_only=True, slug_field="name"
    )
    proxy: "serializers.SlugRelatedField[Proxy]" = serializers.SlugRelatedField(
        read_only=True, slug_field="name"
    )  # pyright: ignore[reportAssignmentType]

    class Meta:
        model = GuardrailEvent
        exclude = ["account", "key_id", "reviewed_by", "reviewed_at"]
        read_only_fields = [field.name for field in GuardrailEvent._meta.fields if field.name != "reviewed"]


__all__ = [
    "GuardrailEventSerializer",
    "GuardrailSerializer",
]
