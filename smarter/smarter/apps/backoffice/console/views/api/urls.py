"""
URL configuration for the dashboard's endpoints in the web console's api.

These are mounted at ``/api/web/console/``, from :mod:`smarter.apps.backoffice.console.api.web.urls`,
and the dashboard's React apps (the dashboard, the welcome dialog, the onboarding hints, the
resource detail dialog) call them.

These endpoints are part of Smarter's Django-React integration. The Django view that renders a
console page reverses their urls and passes them to the page's React app, in the attributes of
its root element, and the app calls them with the browser's Django session and CSRF token. See
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from django.urls import path

from smarter.apps.backoffice.console.const import namespace
from smarter.apps.backoffice.console.dashboard.views.activity import (
    ActivityDetailView,
    ActivityView,
)
from smarter.apps.backoffice.console.dashboard.views.budgets import (
    BudgetChartView,
    BudgetSeriesView,
    BudgetsView,
)
from smarter.apps.backoffice.console.dashboard.views.charges import ChargesView
from smarter.apps.backoffice.console.dashboard.views.community import (
    BlogAnnouncementsView,
    BlogPostsView,
    SlackActivityView,
)
from smarter.apps.backoffice.console.dashboard.views.doodles import NewestDoodlesView
from smarter.apps.backoffice.console.dashboard.views.getting_started import (
    GettingStartedView,
)
from smarter.apps.backoffice.console.dashboard.views.my_resources import (
    MyResourcesView,
)
from smarter.apps.backoffice.console.dashboard.views.onboarding import (
    OnboardingSeenView,
)
from smarter.apps.backoffice.console.dashboard.views.quick_actions import (
    QuickActionsView,
)
from smarter.apps.backoffice.console.dashboard.views.service_health import (
    ServiceHealthView,
)
from smarter.apps.backoffice.console.dashboard.views.welcome import (
    WelcomeDismissView,
    WelcomeView,
)
from smarter.apps.backoffice.console.diagrams.views import (
    BudgetChecksView,
    ChangeReachView,
    PromptPathView,
)
from smarter.apps.core.platform.api.namespaces import path_namespace
from smarter.common.utils import to_snake_case
from smarter.lib import logging

from .resource_detail import (
    ResourceDetailView,
)
from .search import GlobalSearchView

logger = logging.getSmarterLogger(__name__)


class ConsoleApiReverseNames:
    """
    Reverse view names for the dashboard's endpoints in the web console's api.

    Example
    -------
    .. code-block:: python

        from smarter.lib.django.shortcuts import reverse

        url = reverse(ConsoleApiReverseNames.namespace, ConsoleApiReverseNames.my_resources)
    """

    namespace = f"{path_namespace}:{namespace}"

    my_resources = to_snake_case(MyResourcesView.__name__)
    service_health = to_snake_case(ServiceHealthView.__name__)
    token_charges = to_snake_case(ChargesView.__name__)
    budgets = to_snake_case(BudgetsView.__name__)
    budget_series = to_snake_case(BudgetSeriesView.__name__)
    budget_chart = to_snake_case(BudgetChartView.__name__)
    activity = to_snake_case(ActivityView.__name__)
    activity_detail = to_snake_case(ActivityDetailView.__name__)
    newest_doodles = to_snake_case(NewestDoodlesView.__name__)
    blog_posts = to_snake_case(BlogPostsView.__name__)
    blog_announcements = to_snake_case(BlogAnnouncementsView.__name__)
    slack_activity = to_snake_case(SlackActivityView.__name__)
    getting_started = to_snake_case(GettingStartedView.__name__)
    quick_actions = to_snake_case(QuickActionsView.__name__)
    global_search = to_snake_case(GlobalSearchView.__name__)
    resource_detail = to_snake_case(ResourceDetailView.__name__)
    resource_detail_by_locator = f"{resource_detail}_by_locator"
    prompt_path = to_snake_case(PromptPathView.__name__)
    budget_checks = to_snake_case(BudgetChecksView.__name__)
    change_reach = to_snake_case(ChangeReachView.__name__)
    welcome = to_snake_case(WelcomeView.__name__)
    welcome_dismiss = to_snake_case(WelcomeDismissView.__name__)
    onboarding_seen = to_snake_case(OnboardingSeenView.__name__)


urlpatterns = [
    path("my-resources/", MyResourcesView.as_view(), name=ConsoleApiReverseNames.my_resources),
    path("service-health/", ServiceHealthView.as_view(), name=ConsoleApiReverseNames.service_health),
    path("charges/", ChargesView.as_view(), name=ConsoleApiReverseNames.token_charges),
    path("budgets/", BudgetsView.as_view(), name=ConsoleApiReverseNames.budgets),
    path("budgets/chart/", BudgetChartView.as_view(), name=ConsoleApiReverseNames.budget_chart),
    path(
        "budgets/<str:resource_locator>/series/",
        BudgetSeriesView.as_view(),
        name=ConsoleApiReverseNames.budget_series,
    ),
    path("activity/", ActivityView.as_view(), name=ConsoleApiReverseNames.activity),
    path("activity/<str:key>/", ActivityDetailView.as_view(), name=ConsoleApiReverseNames.activity_detail),
    path("doodles/", NewestDoodlesView.as_view(), name=ConsoleApiReverseNames.newest_doodles),
    # the news of The Smarter Project. See smarter.apps.backoffice.console.dashboard.community.
    path("blog-posts/", BlogPostsView.as_view(), name=ConsoleApiReverseNames.blog_posts),
    path("announcements/", BlogAnnouncementsView.as_view(), name=ConsoleApiReverseNames.blog_announcements),
    path("slack-activity/", SlackActivityView.as_view(), name=ConsoleApiReverseNames.slack_activity),
    path("getting-started/", GettingStartedView.as_view(), name=ConsoleApiReverseNames.getting_started),
    path("quick-actions/", QuickActionsView.as_view(), name=ConsoleApiReverseNames.quick_actions),
    path("search/", GlobalSearchView.as_view(), name=ConsoleApiReverseNames.global_search),
    path(
        "resource/<str:kind>/<str:record_locator>/",
        ResourceDetailView.as_view(),
        name=ConsoleApiReverseNames.resource_detail,
    ),
    # a manifest page knows only the record locator: the kind is the resource's.
    path(
        "resource/<str:record_locator>/",
        ResourceDetailView.as_view(),
        name=ConsoleApiReverseNames.resource_detail_by_locator,
    ),
    # the diagrams of what a resource's settings result in. See smarter.apps.backoffice.console.diagrams.
    path(
        "diagrams/<str:record_locator>/prompt-path/",
        PromptPathView.as_view(),
        name=ConsoleApiReverseNames.prompt_path,
    ),
    path(
        "diagrams/<str:record_locator>/budgets/",
        BudgetChecksView.as_view(),
        name=ConsoleApiReverseNames.budget_checks,
    ),
    path(
        "diagrams/<str:record_locator>/change-reach/",
        ChangeReachView.as_view(),
        name=ConsoleApiReverseNames.change_reach,
    ),
    path("welcome/", WelcomeView.as_view(), name=ConsoleApiReverseNames.welcome),
    path("welcome/dismiss/", WelcomeDismissView.as_view(), name=ConsoleApiReverseNames.welcome_dismiss),
    path("onboarding/seen/", OnboardingSeenView.as_view(), name=ConsoleApiReverseNames.onboarding_seen),
]
