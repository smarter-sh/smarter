# pylint: disable=missing-class-docstring
"""
Serializers: a custom domain as JSON, for the people and programs that ask which domains Smarter may use.

The web console's list, ``smarter get`` and the web console's data about an LLMClient all return custom domains, but
for different readers. A person who manages domains wants to see the owner of a domain, its DNS records and the
application on it. A program that reads an LLMClient needs only the domain's own data. There is a serializer for each:

- :class:`CustomDomainListSerializer` is the row of the web console's Custom Domain list, and an item of the CLI's
  ``get`` command.
- :class:`CustomDomainSerializer` is the plain model, which the LLMClient app embeds in its own responses.

Both are read-only. A custom domain is changed with a manifest
(:mod:`smarter.apps.core.customdomain.manifest.brokers.custom_domain`), or with the actions of the console's list.
"""

from rest_framework import serializers

from smarter.apps.core.account.serializers import (
    MetaDataWithOwnershipModelSerializer,
    UserProfileSerializer,
)
from smarter.lib.django.camel_case_serializer import (
    SmarterCamelCaseSerializer,
)

from .manifest.models.custom_domain.const import MANIFEST_KIND as CUSTOM_DOMAIN_KIND
from .models import CustomDomain, CustomDomainDNS


class CustomDomainSerializer(SmarterCamelCaseSerializer):
    """
    A custom domain, as the LLMClient app includes it in an LLMClient's data.

    It contains every field of the model, together with its annotations, which are a property of ``MetaDataModel``
    rather than a column, and which ``"__all__"`` would omit. Every field is read-only (:meth:`get_fields`), so the
    serializer cannot create or change a custom domain.
    """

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
    A custom domain as one row of a list: the domain, and what a person needs to know to manage it.

    Somebody who looks at the web console's Custom Domain list wants to see whether a domain is ready, which
    application answers on it, and which DNS records it has. The row therefore combines the model's fields, such as
    ``domain_name`` and ``verification_status``, with data from related resources.

    The list api of :mod:`smarter.apps.core.customdomain.views.listview.api` serializes each row with it, and the
    broker's ``get`` command each item. In addition to the model's fields, it has:

    - ``manifest_url``: the page of the web console that shows the domain's manifest.
    - ``llmclient``: a summary of the LLMClient that uses the domain, or None. A domain has at most one, because
      ``LLMClient.custom_domain`` is one-to-one. The Proxies that use the domain are not included.
    - ``dns_records``: the domain's DNS records, each with its ``name``, ``type``, ``value`` and ``ttl``.

    ``MetaDataWithOwnershipModelSerializer`` adds ``can_delete`` and ``detail_url``. Every field is read-only.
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
        """
        Return the URL of the page that shows the custom domain's manifest in the web console.

        :param obj: The custom domain.
        :returns: The path of the page, e.g. ``/customdomain/custom-domains/<hashed_id>/``.
        """
        # pylint: disable=C0415
        from django.urls import reverse

        from .urls import CustomDomainReverseNames

        return reverse(
            f"{CustomDomainReverseNames.namespace}:{CustomDomainReverseNames.detailview}",
            kwargs={"hashed_id": obj.hashed_id},
        )

    def get_llmclient(self, obj: CustomDomain):
        """
        Return a summary of the LLMClient that uses the custom domain.

        :param obj: The custom domain.
        :returns: The LLMClient's ``id``, ``name``, ``deployed``, ``url`` (on the custom domain), ``sandbox_url``,
            ``manifest_url`` and ``owner`` (a username), or None if no LLMClient uses the domain.
        """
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
