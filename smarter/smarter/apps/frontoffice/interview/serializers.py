# pylint: disable=missing-class-docstring
"""The serializer of an Interview, for the web console's list of Interviews and the cli's ``get`` command."""

from django.urls import reverse
from rest_framework import serializers

from smarter.apps.core.account.serializers import MetaDataWithOwnershipModelSerializer

from .manifest.models.interview.const import MANIFEST_KIND as INTERVIEW_KIND
from .models import Interview


class InterviewSerializer(MetaDataWithOwnershipModelSerializer):
    """Serialize an :class:`~smarter.apps.frontoffice.interview.models.Interview`, whose fields are all read-only."""

    manifest_url = serializers.SerializerMethodField()
    step_count = serializers.SerializerMethodField()
    ready = serializers.ReadOnlyField()
    rfc1034_compliant_name = serializers.ReadOnlyField()

    class Meta:
        model = Interview
        kind = INTERVIEW_KIND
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

    def get_step_count(self, obj: Interview) -> int:
        """
        Return the number of an Interview's steps, which its list shows.

        :param obj: The Interview.
        :returns: The number of steps.
        """
        steps = obj.steps or []
        return len(steps)

    def get_manifest_url(self, obj: Interview) -> str:
        """
        Return the url of an Interview's page in the web console, which shows its manifest.

        :param obj: The Interview.
        :returns: The path, without the host.
        """
        # pylint: disable=C0415
        from .urls import InterviewReverseNames

        return reverse(
            f"{InterviewReverseNames.namespace}:{InterviewReverseNames.detailview}", kwargs={"hashed_id": obj.hashed_id}
        )


__all__ = ["InterviewSerializer"]
