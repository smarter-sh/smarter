"""
Url patterns of the Orchestrators' REST api, mounted at ``/api/v1/orchestrators/``.

- ``/``: the list of Orchestrators.
- ``/<id>/``: one Orchestrator.
- ``/<id>/orchestrator/``: the endpoint of the Orchestrator itself, which accepts no method yet.
- ``/<id>/runs/``: its runs, and the endpoint that starts one.
- ``/<id>/runs/<run_id>/``: one run.

``<id>`` is the Orchestrator's hashed id, or its primary key, which older clients use.
"""

from django.urls import path

from smarter.common.utils import to_snake_case

from .const import namespace
from .views.default import DefaultOrchestratorApiView
from .views.views import (
    OrchestrationRunsView,
    OrchestrationRunView,
    OrchestratorListView,
    OrchestratorView,
)

app_name = namespace
BY_ID = "by_id"
"""The end of the names of the urls that have an Orchestrator's primary key."""

BY_HASHED_ID = "by_hashed_id"
"""The end of the names of the urls that have an Orchestrator's hashed id."""


class OrchestratorApiV1ReverseViews:
    """
    The url names of the Orchestrators' REST api.

    Each name is that of its view class in snake case, with :data:`BY_ID` or :data:`BY_HASHED_ID` for a view that has a
    url of each form.

    .. code-block:: python

        from django.urls import reverse

        names = OrchestratorApiV1ReverseViews
        url = reverse(
            f"{names.namespace}:{names.orchestrator_view_by_hashed_id}",
            kwargs={"hashed_id": orchestrator.hashed_id},
        )
    """

    namespace = f"api:{namespace}:orchestrator"
    """The full namespace of the urls."""

    orchestrator_view_by_hashed_id = to_snake_case(OrchestratorView.__name__) + BY_HASHED_ID
    """One Orchestrator, by its hashed id."""

    default_orchestrator_api_view_by_hashed_id = to_snake_case(DefaultOrchestratorApiView.__name__) + BY_HASHED_ID
    """The endpoint of the Orchestrator itself, by its hashed id."""

    orchestration_runs_view_by_hashed_id = to_snake_case(OrchestrationRunsView.__name__) + BY_HASHED_ID
    """An Orchestrator's runs, by its hashed id."""

    orchestration_run_view_by_hashed_id = to_snake_case(OrchestrationRunView.__name__) + BY_HASHED_ID
    """One run, by its Orchestrator's hashed id."""

    default_orchestrator_api_view_by_id = to_snake_case(DefaultOrchestratorApiView.__name__)
    """The endpoint of the Orchestrator itself, by its primary key."""

    orchestrator_list_view = to_snake_case(OrchestratorListView.__name__)
    """The list of Orchestrators."""

    orchestrator_view_by_id = to_snake_case(OrchestratorView.__name__) + BY_ID
    """One Orchestrator, by its primary key."""

    orchestration_runs_view_by_id = to_snake_case(OrchestrationRunsView.__name__) + BY_ID
    """An Orchestrator's runs, by its primary key."""

    orchestration_run_view_by_id = to_snake_case(OrchestrationRunView.__name__) + BY_ID
    """One run, by its Orchestrator's primary key."""


urlpatterns = [
    path("", OrchestratorListView.as_view(), name=OrchestratorApiV1ReverseViews.orchestrator_list_view),
    # the paths by id come first: an id is also a str, so <str:hashed_id> would match it,
    # but a hashed id, which starts with 'r', never matches <int:...>.
    # --------------------------------------------------------------------------
    # paths by orchestrator_id
    # --------------------------------------------------------------------------
    path(
        "<int:orchestrator_id>/", OrchestratorView.as_view(), name=OrchestratorApiV1ReverseViews.orchestrator_view_by_id
    ),
    path(
        "<int:orchestrator_id>/orchestrator/",
        DefaultOrchestratorApiView.as_view(),
        name=OrchestratorApiV1ReverseViews.default_orchestrator_api_view_by_id,
    ),
    path(
        "<int:orchestrator_id>/runs/",
        OrchestrationRunsView.as_view(),
        name=OrchestratorApiV1ReverseViews.orchestration_runs_view_by_id,
    ),
    path(
        "<int:orchestrator_id>/runs/<int:run_id>/",
        OrchestrationRunView.as_view(),
        name=OrchestratorApiV1ReverseViews.orchestration_run_view_by_id,
    ),
    # --------------------------------------------------------------------------
    # paths by hashed_id
    # --------------------------------------------------------------------------
    path(
        "<str:hashed_id>/",
        OrchestratorView.as_view(),
        name=OrchestratorApiV1ReverseViews.orchestrator_view_by_hashed_id,
    ),
    path(
        "<str:hashed_id>/orchestrator/",
        DefaultOrchestratorApiView.as_view(),
        name=OrchestratorApiV1ReverseViews.default_orchestrator_api_view_by_hashed_id,
    ),
    path(
        "<str:hashed_id>/runs/",
        OrchestrationRunsView.as_view(),
        name=OrchestratorApiV1ReverseViews.orchestration_runs_view_by_hashed_id,
    ),
    path(
        "<str:hashed_id>/runs/<int:run_id>/",
        OrchestrationRunView.as_view(),
        name=OrchestratorApiV1ReverseViews.orchestration_run_view_by_hashed_id,
    ),
]
