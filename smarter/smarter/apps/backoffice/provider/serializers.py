# pylint: disable=C0115
"""
The Django REST Framework serializers of a Provider, its models and their verifications.

:class:`ProviderSerializer` is a Provider's row as the web console's Provider list and the REST api show it, with its
owner, its api key Secret's name (never its value), its manifest's url and whether it may be deleted
(:class:`~smarter.lib.drf.serializers.MetaDataWithOwnershipModelSerializer`). :class:`ProviderModelSerializer`,
:class:`ProviderVerificationSerializer` and :class:`ProviderModelVerificationSerializer` serialize a model and the
verifications, each with its Provider or model nested. Every field reaches the client camel-cased. The REST api's
published responses are the Pydantic models of :mod:`smarter.apps.backoffice.provider.contract.models`, which a test
holds equal to these serializers' output.
"""

from rest_framework import serializers

from smarter.apps.core.account.serializers import (
    MetaDataWithOwnershipModelSerializer,
    UserMiniSerializer,
    UserProfileSerializer,
)
from smarter.apps.core.secret.serializers import SecretMiniSerializer
from smarter.common.exceptions import SmarterException
from smarter.lib.django.camel_case_serializer import (
    SmarterCamelCaseSerializer,
)

from .manifest.models.provider.const import MANIFEST_KIND as PROVIDER_KIND
from .models import (
    Provider,
    ProviderModel,
    ProviderModelVerification,
    ProviderVerification,
    get_model_for_provider,
    get_models_for_provider,
    get_provider,
    get_providers,
)


class ProviderSerializer(MetaDataWithOwnershipModelSerializer):
    """
    Serialize a Provider: its fields, its owner, and who accepted its terms of service.

    ``api_key`` is the Secret that holds the key, by its name and never its value.
    """

    user_profile = UserProfileSerializer()
    api_key = SecretMiniSerializer(read_only=True)
    is_official_provider = serializers.BooleanField(read_only=True)
    tos_accepted = serializers.BooleanField(read_only=True)
    rfc1034_compliant_name = serializers.CharField(read_only=True)
    tos_accepted_by = UserMiniSerializer(read_only=True)

    class Meta:
        model = Provider
        kind = PROVIDER_KIND
        fields = [
            "id",
            "created_at",
            "updated_at",
            "name",
            "user_profile",
            "status",
            "description",
            "version",
            "annotations",
            "sharing",
            "tags",
            "manifest_url",
            "ready",
            "is_default",
            "is_active",
            "is_verified",
            "is_featured",
            "is_deprecated",
            "is_flagged",
            "is_suspended",
            "base_url",
            "api_key",
            "default_model",
            "connectivity_test_path",
            "logo",
            "website_url",
            "ownership_requested",
            "contact_email",
            "contact_email_verified",
            "support_email",
            "support_email_verified",
            "docs_url",
            "terms_of_service_url",
            "privacy_policy_url",
            "is_official_provider",
            "tos_accepted",
            "tos_accepted_at",
            "tos_accepted_by",
            "rfc1034_compliant_name",
        ]
        read_only_fields = ["created_at", "updated_at", "manifest_url", "ready"]

    def get_queryset(self):
        """
        Return the Provider named by the ``name`` query parameter, or else every active Provider.

        :returns: The Providers queryset; empty if the active Providers can't be read.
        :raises SmarterException: If ``name`` is given, and no usable Provider has that name.
        """
        name = self.request.GET.get("name")  # type: ignore
        if name:
            provider = get_provider(provider_name=name)
            return Provider.objects.filter(pk=provider.pk)

        try:
            providers = get_providers()
        except SmarterException:
            return Provider.objects.none()

        pks = [p.pk for p in providers]
        queryset = Provider.objects.filter(pk__in=pks)
        return queryset


class ProviderModelSerializer(SmarterCamelCaseSerializer):
    """
    Serialize a Provider's model: every field, with its Provider.

    The keys are in camel case, e.g. ``supportsTools``.
    """

    provider = ProviderSerializer(read_only=True)

    class Meta:
        model = ProviderModel
        fields = "__all__"
        read_only_fields = ["created_at", "updated_at", "provider"]

    def get_queryset(self):
        """
        Return the models selected by the ``name`` and ``model_name`` query parameters.

        With both, the one model; with ``name`` only, that Provider's models; with neither, every
        active model.

        :returns: The ProviderModels queryset; empty if the Provider or model is not found.
        """

        name = self.request.GET.get("name")  # type: ignore
        model_name = self.request.GET.get("model_name")  # type: ignore

        # get_model_for_provider() and get_models_for_provider() return each model's settings, not
        # its row, so the rows are found by their provider's id and their name.
        if name and model_name:
            try:
                provider_model = get_model_for_provider(provider_name=name, model_name=model_name)
            except SmarterException:
                return ProviderModel.objects.none()
            queryset = ProviderModel.objects.filter(
                provider_id=provider_model["provider_id"], name=provider_model["model"]
            )
            return queryset

        if name:
            try:
                provider_models = get_models_for_provider(provider_name=name)
            except SmarterException:
                return ProviderModel.objects.none()
            provider_ids = {provider_model["provider_id"] for provider_model in provider_models}
            model_names = [provider_model["model"] for provider_model in provider_models]
            queryset = ProviderModel.objects.filter(provider_id__in=provider_ids, name__in=model_names)
            return queryset

        queryset = ProviderModel.objects.filter(is_active=True)
        return queryset


class ProviderVerificationSerializer(SmarterCamelCaseSerializer):
    """
    Serialize one check of a Provider: its type, its result and its dates, with its Provider.

    The keys are in camel case, e.g. ``isSuccessful``.
    """

    provider = ProviderSerializer(read_only=True)

    class Meta:
        model = ProviderVerification
        fields = "__all__"
        read_only_fields = ["created_at", "updated_at", "provider"]

    def get_queryset(self):
        """
        Return the Provider verifications selected by the ``name`` and ``verification_type`` query parameters.

        With ``name``, that Provider's verifications, filtered by ``verification_type`` when given;
        without it, every active verification.

        :returns: The ProviderVerifications queryset; empty if the Provider is not found.
        """
        name = self.request.GET.get("name")  # type: ignore
        verification_type = self.request.GET.get("verification_type")  # type: ignore

        if name:
            try:
                provider = get_provider(provider_name=name)
                queryset = ProviderVerification.objects.filter(provider=provider)
            except SmarterException:
                return ProviderVerification.objects.none()
            if verification_type:
                queryset = queryset.filter(verification_type__iexact=verification_type)
            return queryset

        # ProviderVerification has no is_active: an active verification is one of an active Provider.
        queryset = ProviderVerification.objects.filter(provider__is_active=True)
        return queryset


class ProviderModelVerificationSerializer(SmarterCamelCaseSerializer):
    """
    Serialize one check of a Provider's model: its type, its result and its dates, with the model.

    The keys are in camel case, e.g. ``isSuccessful``.
    """

    provider_model = ProviderModelSerializer(read_only=True)

    class Meta:
        model = ProviderModelVerification
        fields = "__all__"
        read_only_fields = ["created_at", "updated_at", "provider_model"]

    def get_queryset(self):
        """
        Return the verifications of the model named by the ``name`` and ``model_name`` query parameters.

        Filtered by the ``verification_type`` query parameter when given.

        :returns: The ProviderModelVerifications queryset; empty if the model is not found.
        """
        try:
            provider_model = get_model_for_provider(
                provider_name=self.request.GET.get("name"), model_name=self.request.GET.get("model_name")  # type: ignore
            )
        except SmarterException:
            return ProviderModelVerification.objects.none()

        # the model's settings, not its row: its row is found by its provider's id and its name.
        queryset = ProviderModelVerification.objects.filter(
            provider_model__provider_id=provider_model["provider_id"], provider_model__name=provider_model["model"]
        )
        verification_type = self.request.GET.get("verification_type")  # type: ignore
        if verification_type:
            queryset = queryset.filter(verification_type__iexact=verification_type)
        return queryset
