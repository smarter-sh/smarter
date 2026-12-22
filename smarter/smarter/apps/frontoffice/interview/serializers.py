# pylint: disable=missing-class-docstring
"""Interview serializers."""

from django.urls import reverse
from rest_framework import serializers

from smarter.apps.core.account.serializers import MetaDataWithOwnershipModelSerializer
from smarter.apps.frontoffice.interview.manifest.models.interview.const import (
    MANIFEST_KIND as INTERVIEW_KIND,
)

from .models import Interview


class InterviewSerializer(MetaDataWithOwnershipModelSerializer):
    """Serializer for the smarter.apps.frontoffice.interview.models.Interview model.

    All fields are read only.
    """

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
        """The number of the Interview's steps, which its list shows."""
        steps = obj.steps or []
        return len(steps)

    def get_manifest_url(self, obj: Interview) -> str:
        """The URL of the Interview's detail view, which renders its manifest."""
        # pylint: disable=C0415
        from .urls import InterviewReverseNames

        return reverse(
            f"{InterviewReverseNames.namespace}:{InterviewReverseNames.detailview}", kwargs={"hashed_id": obj.hashed_id}
        )


__all__ = ["InterviewSerializer"]
