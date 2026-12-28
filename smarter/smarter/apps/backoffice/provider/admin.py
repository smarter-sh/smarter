# pylint: disable=W0212
"""
The Provider app's models in the Django admin: Providers and their models, with their verifications inline.

:class:`ProviderAdmin` and :class:`ProviderModelAdmin` are registered on Smarter's restricted admin site, where a
staff user sees the rows of the accounts that the admin site lets them see
(:class:`~smarter.apps.core.account.admin.site.SmarterCustomerModelAdmin`). A Provider's verifications and its
models' verifications are shown inline, read-only in their dates, so that an admin can see why a Provider or a model
isn't verified. Providers are written through their manifests; the admin is for looking, and for repairs.
"""

from django.contrib import admin

from smarter.apps.core.account.admin.site import (
    SmarterCustomerModelAdmin,
    smarter_admin_user,
    smarter_restricted_admin_site,
)
from smarter.apps.core.account.models import get_resolved_user

from .models import (
    Provider,
    ProviderModel,
    ProviderModelVerification,
    ProviderVerification,
)


class ProviderModelVerificationAdmin(admin.StackedInline):
    """
    The verifications of a Provider's model, shown on the model's page in the Django admin.

    There is one for each capability that was checked, with its result and its dates, so that an administrator can see
    which check failed. The dates are read-only.
    """

    model = ProviderModelVerification

    readonly_fields = (
        "created_at",
        "updated_at",
    )
    list_display = ["created_at", "provider_model", "verification_type", "is_successful", "is_valid"]

    def get_queryset(self, request):
        """
        Return every provider model verification to an authenticated user, and none otherwise.

        :param request: The admin request.
        :returns: The verifications queryset, or an empty queryset.
        """
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        if user is None:
            return qs.none()
        if user.is_authenticated:
            return qs
        return qs.none()


class ProviderVerificationAdmin(admin.StackedInline):
    """
    The verifications of a Provider, shown on the Provider's page in the Django admin.

    There is one for each check, with its result and its dates, so that an administrator can see which check failed. The
    dates are read-only.
    """

    model = ProviderVerification

    readonly_fields = (
        "created_at",
        "updated_at",
    )
    list_display = ["created_at", "provider", "verification_type", "is_successful", "is_valid"]

    def get_queryset(self, request):
        """
        Return every provider verification to an authenticated user, and none otherwise.

        :param request: The admin request.
        :returns: The verifications queryset, or an empty queryset.
        """
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)

        if user is None:
            return qs.none()
        if user.is_authenticated:
            return qs
        return qs.none()


class ProviderAdmin(SmarterCustomerModelAdmin):
    """
    The Django admin's page of Providers, with each Provider's verifications.

    :class:`~smarter.apps.core.account.admin.site.SmarterCustomerModelAdmin` shows staff users only the Providers of
    their own account. The search covers the name, description, base url, default model and owner's username.
    """

    model = Provider
    search_fields = ("name", "description", "base_url", "default_model", "user_profile__user__username")
    inlines = [ProviderVerificationAdmin]

    readonly_fields = (
        "created_at",
        "updated_at",
    )

    list_display = ["name", "status", "is_active", "user_profile", "created_at", "updated_at"]


class ProviderModelAdmin(SmarterCustomerModelAdmin):
    """
    The Django admin's page of the Providers' models, with each model's verifications.

    A model has no owner of its own, so a staff user sees the models of the Providers that they have ownership
    permission for: see :meth:`get_queryset`.
    """

    model = ProviderModel
    search_fields = ("name", "provider__name")
    inlines = [ProviderModelVerificationAdmin]

    readonly_fields = (
        "created_at",
        "updated_at",
    )
    list_display = ["provider", "name", "context_window", "created_at", "is_active"]

    def get_queryset(self, request):
        """
        Return the models of the Providers that the requesting user has ownership permission for.

        :param request: The admin request.
        :returns: The permitted rows, or an empty queryset if the request has no authenticated user.
        """
        user = smarter_admin_user(request)
        qs = super().get_queryset(request)
        if user is None:
            return qs.none()
        if user.is_superuser:
            return qs
        return qs.filter(provider__in=Provider.objects.with_ownership_permission_for(user=user))


# Provider Models
smarter_restricted_admin_site.register(Provider, ProviderAdmin)
smarter_restricted_admin_site.register(ProviderModel, ProviderModelAdmin)
