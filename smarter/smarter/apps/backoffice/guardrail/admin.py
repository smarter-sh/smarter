# pylint: disable=W0212
"""
Admin configuration for the guardrail app.

.. note::

    **Experimental.** The Guardrail was designed and coded by Claude Code (Anthropic's
    Claude Opus 5.5), with Lawrence McDaniel as co-author. It is experimental, and will
    be documented.
"""

from django.contrib import admin
from django.utils import timezone

from smarter.apps.core.account.admin.site import (
    SmarterCustomerModelAdmin,
    smarter_restricted_admin_site,
)
from smarter.apps.core.account.models import User, get_resolved_user
from smarter.lib import logging

from .models import Guardrail, GuardrailEvent
from .services.events import review_events
from .services.visibility import (
    reviewable_events,
    visible_events,
)

logger = logging.getSmarterLogger(__name__)


class GuardrailAdmin(SmarterCustomerModelAdmin):
    """
    Guardrail model admin.

    This is a primary Smarter resource, that descends directly from
    MetaDataWithOwnershipModel. Visibility of Guardrails is determined by ownership and role.
    Guardrails are configured with manifests.
    """

    model = Guardrail

    readonly_fields = ("created_at", "updated_at")
    list_display = [
        "name",
        "user_profile",
        "stage",
        "category",
        "strategy",
        "action",
        "mode",
        "severity",
        "priority",
        "is_active",
        "updated_at",
    ]
    list_filter = ["stage", "category", "strategy", "action", "mode", "is_active"]
    search_fields = ["name", "description"]
    ordering = ["priority", "name"]

    def get_queryset(self, request):
        """
        Return the Guardrails that the user has permission to manage.

        :param request: The admin request.
        :returns: The Guardrails, or none for a user who can't be resolved.
        """
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        if not isinstance(user, User):
            return qs.none()
        return qs.filter(id__in=Guardrail.objects.with_ownership_permission_for(user=user).values("id"))


class GuardrailEventAdmin(SmarterCustomerModelAdmin):
    """
    The Django admin of guardrail events: the review queue.

    Events are read only, except ``reviewed``, which records who reviewed the event, and when. A user sees the events of
    the LLMClients and the Proxies that they manage, whose prompts the events excerpt: see
    :func:`~smarter.apps.backoffice.guardrail.services.visibility.visible_events`. Only an administrator of the account,
    or a superuser, may review them.
    """

    model = GuardrailEvent

    list_display = [
        "created_at",
        "guardrail_name",
        "llmclient",
        "proxy",
        "stage",
        "category",
        "disposition",
        "severity",
        "confidence",
        "reviewed",
        "reviewed_by",
        "reviewed_at",
    ]
    list_filter = ["disposition", "reviewed", "stage", "category", "severity", "mode"]
    search_fields = ["guardrail_name", "session_key", "rationale"]
    date_hierarchy = "created_at"
    ordering = ["-created_at"]
    actions = ["mark_reviewed"]

    def get_readonly_fields(self, request, obj=None):
        """
        Make every field read-only except ``reviewed``, and that too for a user who may not review the event.

        :param request: The admin request.
        :param obj: The GuardrailEvent being edited, or None.
        :returns: The names of every GuardrailEvent field other than ``reviewed``, or of every field.
        """
        names = [field.name for field in GuardrailEvent._meta.fields]
        if obj is not None:
            user = get_resolved_user(request.user)  # type: ignore
            if not reviewable_events(user).filter(pk=obj.pk).exists():
                return names
        names.remove("reviewed")
        return names

    def has_add_permission(self, request, obj=None):
        """
        Forbid adding GuardrailEvents in the admin; the guardrail pipeline records them.

        :param request: The admin request.
        :param obj: Unused.
        :returns: Always False.
        """
        return False

    def get_queryset(self, request):
        """
        Return the events of the LLMClients and Proxies that the user manages.

        :param request: The admin request.
        :returns: The events.
        """
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        return visible_events(user, qs)

    def save_model(self, request, obj, form, change):
        """
        Save an event's ``reviewed``, with who reviewed it, and when, or neither once it is unticked.

        :param request: The admin request, whose user is the reviewer.
        :param obj: The GuardrailEvent.
        :param form: The admin form, which says whether ``reviewed`` changed.
        :param change: Unused: events are never added here.
        """
        if "reviewed" in form.changed_data:
            obj.reviewed_by = get_resolved_user(request.user) if obj.reviewed else None
            obj.reviewed_at = timezone.now() if obj.reviewed else None
        super().save_model(request, obj, form, change)

    @admin.action(description="Mark the selected events as reviewed")
    def mark_reviewed(self, request, queryset):
        """
        Mark events as reviewed.

        Records the admin user as their reviewer, then reports the count of those that were marked: those that the
        user may review, and that weren't reviewed yet.

        :param request: The admin request.
        :param queryset: The selected GuardrailEvents.
        """
        user = get_resolved_user(request.user)  # type: ignore
        updated = review_events(queryset, user) if isinstance(user, User) else 0
        self.message_user(request, f"{updated} event(s) marked as reviewed.")


smarter_restricted_admin_site.register(Guardrail, GuardrailAdmin)
smarter_restricted_admin_site.register(GuardrailEvent, GuardrailEventAdmin)
