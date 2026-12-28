# pylint: disable=W0212
"""
The Django admin of Orchestrators and their runs.

Both are registered on the platform's restricted admin site. A user sees the Orchestrators that they may change, and the
runs of those Orchestrators. Runs and their steps are an audit trail, so they can be read, but not added or changed.
"""

from django.contrib import admin

from smarter.apps.core.account.admin.site import (
    SmarterCustomerModelAdmin,
    smarter_restricted_admin_site,
)
from smarter.apps.core.account.models import User, get_resolved_user
from smarter.lib import logging

from .models import (
    OrchestrationRun,
    OrchestrationStep,
    Orchestrator,
)

logger = logging.getSmarterLogger(__name__)


class OrchestratorAdmin(SmarterCustomerModelAdmin):
    """
    The admin of the :class:`~smarter.apps.backoffice.orchestrator.models.Orchestrator` model.

    It lists the Orchestrators that the user has ownership permission for.
    """

    model = Orchestrator

    readonly_fields = (
        "created_at",
        "updated_at",
    )
    list_display = [
        "name",
        "user_profile",
        "description",
        "created_at",
        "updated_at",
    ]
    ordering = ["-updated_at"]

    def ready(self, obj: Orchestrator) -> bool:
        """
        Return whether the Orchestrator is ready, for the admin list.

        :param obj: The Orchestrator.
        :returns: The Orchestrator's ``ready`` property.
        """
        return obj.ready

    def mode(self, obj: Orchestrator) -> str:
        """
        Return the mode of the Orchestrator's url, for the admin list.

        :param obj: The Orchestrator.
        :returns: ``obj.mode(obj.url)``.
        """
        return obj.mode(obj.url)  # type: ignore

    def get_queryset(self, request):
        """
        Return the Orchestrators that the user has ownership permission for.

        :param request: The admin request.
        :returns: The Orchestrators with ownership permission for the user, or an empty queryset if the request has no
            resolved user.
        """
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        if not isinstance(user, User):
            return qs.none()
        return Orchestrator.objects.with_ownership_permission_for(user=user)


class OrchestrationStepInline(admin.TabularInline):
    """
    The steps of a run, on the run's page.

    Each row is one call of an LLMClient. The steps are in the order in which they started, and are read-only.
    """

    model = OrchestrationStep
    extra = 0
    fields = ("sequence", "harness", "prompt", "status", "error_message", "created_at")
    readonly_fields = fields
    can_delete = False
    ordering = ("sequence",)

    def has_add_permission(self, request, obj=None) -> bool:
        """
        Refuse to add a step by hand: the runtime records the steps as it executes them.

        :param request: The admin request.
        :param obj: The run, or None.
        :returns: False.
        """
        return False


class OrchestrationRunAdmin(SmarterCustomerModelAdmin):
    """
    The admin of the :class:`~smarter.apps.backoffice.orchestrator.models.OrchestrationRun` model, which is read-only.

    A run's page shows its steps. A user sees the runs of the Orchestrators that they have ownership permission for.
    """

    model = OrchestrationRun
    inlines = [OrchestrationStepInline]

    list_display = [
        "created_at",
        "orchestrator",
        "status",
        "iteration_count",
        "started_by",
        "started_at",
        "completed_at",
    ]
    list_filter = ["status"]
    search_fields = ["orchestrator__name", "objective"]
    date_hierarchy = "created_at"
    ordering = ["-created_at"]

    def get_readonly_fields(self, request, obj=None):
        """
        Return the name of every field, so that no field of a run can be edited.

        :param request: The admin request.
        :param obj: The run, or None.
        :returns: Every field's name.
        """
        return [field.name for field in OrchestrationRun._meta.fields]

    def has_add_permission(self, request, obj=None) -> bool:
        """
        Refuse to add a run by hand: runs are started through the api, or from a conversation.

        :param request: The admin request.
        :param obj: Unused.
        :returns: False.
        """
        return False

    def get_queryset(self, request):
        """
        Return the runs of the Orchestrators that the user has ownership permission for.

        :param request: The admin request.
        :returns: The permitted runs, or an empty queryset if the request has no resolved user.
        """
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        if not isinstance(user, User):
            return qs.none()
        orchestrators = Orchestrator.objects.with_ownership_permission_for(user=user)
        return qs.filter(orchestrator__in=orchestrators)


smarter_restricted_admin_site.register(Orchestrator, OrchestratorAdmin)
smarter_restricted_admin_site.register(OrchestrationRun, OrchestrationRunAdmin)
