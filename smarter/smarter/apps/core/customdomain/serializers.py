# pylint: disable=missing-class-docstring
"""CustomDomain serializers."""

from rest_framework import serializers

from smarter.apps.core.account.serializers import (
    MetaDataWithOwnershipModelSerializer,
    UserProfileSerializer,
)
from smarter.apps.core.customdomain.manifest.models.custom_domain.const import (
    MANIFEST_KIND as CUSTOM_DOMAIN_KIND,
)
from smarter.apps.core.platform.api.camel_case_serializer import (
    SmarterCamelCaseSerializer,
)

from .models import CustomDomain, CustomDomainDNS


class CustomDomainSerializer(SmarterCamelCaseSerializer):
    """A custom domain: every model field, plus its annotations, all read-only."""

    # annotations is a property of MetaDataModel, not a column, so "__all__" leaves it out.
    annotations = serializers.JSONField(required=False)

    class Meta:
        model = CustomDomain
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


class CustomDomainListSerializer(MetaDataWithOwnershipModelSerializer):
    """
    A custom domain: the resource's metadata and owner, the domain, the llmclient that it serves, and its DNS records.

    Used by the Custom Domain list in the web console, and by the CustomDomain broker's ``get``.
    """

    user_profile = UserProfileSerializer(read_only=True)
    manifest_url = serializers.SerializerMethodField()
    llmclient = serializers.SerializerMethodField()
    dns_records = serializers.SerializerMethodField()

    # pylint: disable=missing-class-docstring
    class Meta(MetaDataWithOwnershipModelSerializer.Meta):
        model = CustomDomain
        kind = CUSTOM_DOMAIN_KIND
        fields = [
            "id",
            "created_at",
            "updated_at",
            "name",
            "user_profile",
            "description",
            "version",
            "annotations",
            "sharing",
            "tags",
            "domain_name",
            "aws_hosted_zone_id",
            "verification_status",
            "verified_at",
            "verification_message",
            "manifest_url",
            "llmclient",
            "dns_records",
        ]
        read_only_fields = fields

    def get_manifest_url(self, obj: CustomDomain) -> str:
        """The URL of the custom domain's detail view, which renders its manifest."""
        # pylint: disable=C0415
        from django.urls import reverse

        from .urls import CustomDomainReverseNames

        return reverse(
            f"{CustomDomainReverseNames.namespace}:{CustomDomainReverseNames.detailview}",
            kwargs={"hashed_id": obj.hashed_id},
        )

    def get_llmclient(self, obj: CustomDomain):
        """The llmclient that the domain serves, or None if no llmclient uses it."""
        llmclient = getattr(obj, "llmclient", None)
        if llmclient is None:
            return None
        return {
            "id": llmclient.id,
            "name": llmclient.name,
            "deployed": llmclient.deployed,
            "url": llmclient.custom_url,
            "sandbox_url": llmclient.sandbox_url,
            "manifest_url": llmclient.manifest_url,
            "owner": llmclient.user_profile.user.username,
        }

    def get_dns_records(self, obj: CustomDomain):
        """
        Return the custom domain's DNS records, ordered by record name.

        :param obj: The custom domain.
        :returns: One ``{"name", "type", "value", "ttl"}`` dict per
            :class:`~smarter.apps.core.customdomain.models.CustomDomainDNS` row.
        """
        records = CustomDomainDNS.objects.filter(custom_domain=obj).order_by("record_name")
        dns_records = []
        for record in records:
            dns_record = {
                "name": record.record_name,
                "type": record.record_type,
                "value": record.record_value,
                "ttl": record.record_ttl,
            }
            dns_records.append(dns_record)
        return dns_records


__all__ = [
    "CustomDomainListSerializer",
    "CustomDomainSerializer",
]
