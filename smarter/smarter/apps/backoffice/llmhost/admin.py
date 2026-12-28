# pylint: disable=W0212
"""
The Django admin of the llmhost app: LLMHosts, LLMHostComputes, and the events of LLMHosts.

Both kinds are configured with manifests, so what Smarter observes of them is read only here. The one action, on
LLMHostComputes, reconciles their node groups.
"""

from django.contrib import admin

from smarter.apps.core.account.admin.site import (
    SmarterCustomerModelAdmin,
    smarter_restricted_admin_site,
)
from smarter.apps.core.account.models import User, get_resolved_user
from smarter.lib import logging

from .models import LLMHost, LLMHostCompute, LLMHostEvent

logger = logging.getSmarterLogger(__name__)


class LLMHostAdmin(SmarterCustomerModelAdmin):
    """
    LLMHost model admin.

    This is a primary Smarter resource, that descends directly from
    MetaDataWithOwnershipModel. Visibility of LLMHosts is determined by ownership and role.
    LLMHosts are configured with manifests, and launched with ``smarter deploy``, so the
    observed state is read only.
    """

    model = LLMHost

    readonly_fields = (
        "created_at",
        "updated_at",
        "status",
        "status_message",
        "ready_replicas",
        "endpoint_url",
        "public_url",
        "health_check_url",
        "last_health_check_at",
        "last_health_ok",
        "deployed_at",
    )
    list_display = [
        "name",
        "user_profile",
        "model_repository",
        "inference_engine",
        "compute",
        "gpu_count",
        "replicas",
        "status",
        "updated_at",
    ]
    list_filter = ["status", "inference_engine", "model_source", "model_task"]
    search_fields = ["name", "model_repository", "description"]
    ordering = ["-updated_at"]

    def get_queryset(self, request):
        """
        Return the LLMHosts that the user may see, by ownership and role.

        :param request: The admin request.
        :returns: The visible LLMHosts, or none if the user cannot be resolved.
        """
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        if not isinstance(user, User):
            return qs.none()
        return LLMHost.objects.with_ownership_permission_for(user=user)


class LLMHostEventAdmin(SmarterCustomerModelAdmin):
    """
    The Django admin of the events of LLMHosts.

    Events are read only.

    A user sees the events of the LLMHosts that they manage.
    """

    model = LLMHostEvent

    list_display = ["created_at", "llmhost_name", "event_type", "status", "message"]
    date_hierarchy = "created_at"
    list_filter = ["event_type", "status"]
    search_fields = ["llmhost_name", "message"]
    ordering = ["-created_at"]

    def get_readonly_fields(self, request, obj=None):
        """
        Return every field of LLMHostEvent: events are read only.

        :param request: The admin request.
        :param obj: The event being viewed, if any.
        :returns: The names of all of the model's fields.
        """
        return [field.name for field in LLMHostEvent._meta.fields]

    def has_add_permission(self, request, obj=None):
        """
        Refuse to add events in the admin: Smarter records them.

        :param request: The admin request.
        :param obj: Unused.
        :returns: False.
        """
        return False

    def get_queryset(self, request):
        """
        Return the events of the LLMHosts that the user manages.

        :param request: The admin request.
        :returns: The events, or none if the user cannot be resolved.
        """
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        if not isinstance(user, User):
            return qs.none()
        llmhosts = LLMHost.objects.with_ownership_permission_for(user=user).values("id")
        return qs.filter(llmhost__in=llmhosts)


class LLMHostComputeAdmin(SmarterCustomerModelAdmin):
    """
    LLMHostCompute model admin: the kinds of node, and node groups, that LLMHosts run on.

    LLMHostComputes are configured with manifests, so the node group's observed state is read
    only. Visibility is determined by ownership and role: the built-in ones are owned by the
    Smarter admin.
    """

    model = LLMHostCompute

    readonly_fields = (
        "created_at",
        "updated_at",
        "nodegroup_status",
        "desired_nodes",
        "ready_nodes",
        "status_message",
        "last_reconciled_at",
    )
    list_display = [
        "name",
        "user_profile",
        "instance_type",
        "gpu_type",
        "gpu_count",
        "price_per_hour",
        "nodegroup_status",
        "ready_nodes",
        "desired_nodes",
        "max_nodes",
    ]
    list_filter = ["gpu_type", "nodegroup_status"]
    search_fields = ["name", "instance_type", "description"]
    ordering = ["name"]
    actions = ["reconcile"]

    def get_queryset(self, request):
        """
        Return the LLMHostComputes that the user may see, by ownership and role.

        :param request: The admin request.
        :returns: The visible LLMHostComputes, or none if the user cannot be resolved.
        """
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        if not isinstance(user, User):
            return qs.none()
        return LLMHostCompute.objects.with_ownership_permission_for(user=user)

    @admin.action(description="Reconcile the node groups with their LLMHosts")
    def reconcile(self, request, queryset):
        """
        Queue the reconcile of each selected LLMHostCompute's node group with its LLMHosts.

        The infrastructure worker calls the cloud provider (``reconcile_llmhost_compute``): the node group
        may be created, and nodes added or removed. Each compute's status message then says what it did.

        :param request: The admin request.
        :param queryset: The selected LLMHostComputes.
        """
        # pylint: disable=import-outside-toplevel
        from .manifest.enum import SAMLLMHostQueuedMessage
        from .tasks import queue_reconcile

        for compute in queryset:
            queue_reconcile(compute)
            self.message_user(request, f"{compute}: {SAMLLMHostQueuedMessage.RECONCILE.value}")


smarter_restricted_admin_site.register(LLMHost, LLMHostAdmin)
smarter_restricted_admin_site.register(LLMHostCompute, LLMHostComputeAdmin)
smarter_restricted_admin_site.register(LLMHostEvent, LLMHostEventAdmin)
