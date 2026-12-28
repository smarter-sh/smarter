# pylint: disable=missing-class-docstring,W0212
"""
Django REST framework serializers of the llmhost app's models, for the web console's lists and the cli.

Their fields are read only, because LLMHosts and LLMHostComputes change only by applying manifests.
"""

from django.urls import reverse
from rest_framework import serializers

from smarter.apps.core.account.serializers import MetaDataWithOwnershipModelSerializer

from .manifest.models.llmhost.const import MANIFEST_KIND as LLMHOST_KIND
from .manifest.models.llmhost_compute.const import MANIFEST_KIND as LLMHOST_COMPUTE_KIND
from .models import LLMHost, LLMHostCompute


class LLMHostSerializer(MetaDataWithOwnershipModelSerializer):
    """
    The serializer of an :class:`~smarter.apps.backoffice.llmhost.models.LLMHost`.

    It has every field, and the url of its page.
    """

    manifest_url = serializers.SerializerMethodField()

    class Meta:
        model = LLMHost
        kind = LLMHOST_KIND
        fields = "__all__"

    def get_fields(self):
        """Return every field, read only: LLMHosts change only by applying manifests."""
        fields = super().get_fields()
        for field in fields.values():
            field.read_only = True
        return fields

    def get_manifest_url(self, obj: LLMHost) -> str:
        """
        Return the url of the LLMHost's page in the web console, which shows its manifest.

        :param obj: The LLMHost.
        :returns: The url's path.
        """
        # pylint: disable=C0415
        from .urls import LLMHostReverseNames

        return reverse(
            f"{LLMHostReverseNames.namespace}:{LLMHostReverseNames.detailview}", kwargs={"hashed_id": obj.hashed_id}
        )


class LLMHostComputeSerializer(MetaDataWithOwnershipModelSerializer):
    """
    The serializer of an :class:`~smarter.apps.backoffice.llmhost.models.LLMHostCompute`.

    It has every field, the url of its page, the name of its node group, and the number of its LLMHosts.
    """

    manifest_url = serializers.SerializerMethodField()
    nodegroup_name = serializers.SerializerMethodField()
    llmhost_count = serializers.SerializerMethodField()

    class Meta:
        model = LLMHostCompute
        kind = LLMHOST_COMPUTE_KIND
        fields = "__all__"

    def get_fields(self):
        """Return every field, read only: LLMHostComputes change only by applying manifests."""
        fields = super().get_fields()
        for field in fields.values():
            field.read_only = True
        return fields

    def get_manifest_url(self, obj: LLMHostCompute) -> str:
        """
        Return the url of the LLMHostCompute's page in the web console, which shows its manifest.

        :param obj: The LLMHostCompute.
        :returns: The url's path.
        """
        # pylint: disable=C0415
        from .urls import LLMHostReverseNames

        return reverse(
            f"{LLMHostReverseNames.namespace}:{LLMHostReverseNames.compute_detailview}",
            kwargs={"hashed_id": obj.hashed_id},
        )

    def get_nodegroup_name(self, obj: LLMHostCompute) -> str:
        """
        Return the cloud's name of the compute's node group.

        :param obj: The LLMHostCompute.
        :returns: The name, e.g. ``smarter-alpha-12-gpu-l4-1x``.
        """
        return obj.nodegroup_name

    def get_llmhost_count(self, obj: LLMHostCompute) -> int:
        """
        Return the number of LLMHosts that run on the compute.

        :param obj: The LLMHostCompute.
        :returns: The number.
        """
        return obj.llmhosts.count()  # type: ignore[attr-defined]


__all__ = [
    "LLMHostComputeSerializer",
    "LLMHostSerializer",
]
