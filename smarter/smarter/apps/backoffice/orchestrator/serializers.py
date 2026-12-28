# pylint: disable=missing-class-docstring,W0212
"""
The serializer of an Orchestrator for the web console and the api.

The web console's Orchestrator list (:mod:`smarter.apps.backoffice.orchestrator.views.listview.api`) returns its data.
The REST api describes an Orchestrator with the Pydantic model
:class:`~smarter.apps.backoffice.orchestrator.contract.models.OrchestratorApiOrchestrator` instead.
"""

from django.urls import reverse
from rest_framework import serializers

from smarter.apps.core.account.serializers import MetaDataWithOwnershipModelSerializer

from .manifest.models.orchestrator.const import MANIFEST_KIND as ORCHESTRATOR_KIND
from .models import Orchestrator


class OrchestratorSerializer(MetaDataWithOwnershipModelSerializer):
    """
    Serialize an :class:`~smarter.apps.backoffice.orchestrator.models.Orchestrator`, for reading only.

    It adds the url of the Orchestrator's manifest page to the fields of the model, and to those that
    :class:`~smarter.apps.core.account.serializers.MetaDataWithOwnershipModelSerializer` adds.
    """

    manifest_url = serializers.SerializerMethodField()

    class Meta:
        model = Orchestrator
        kind = ORCHESTRATOR_KIND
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

    def get_manifest_url(self, obj: Orchestrator) -> str:
        """
        Return the url of the Orchestrator's page in the web console, which shows its manifest.

        :param obj: The Orchestrator.
        :returns: The path, e.g. ``/orchestrator/orchestrators/<hashed_id>/``.
        """
        # pylint: disable=C0415
        from .urls import OrchestratorReverseNames

        return reverse(
            f"{OrchestratorReverseNames.namespace}:{OrchestratorReverseNames.detailview}",
            kwargs={"hashed_id": obj.hashed_id},
        )


__all__ = [
    "OrchestratorSerializer",
]
