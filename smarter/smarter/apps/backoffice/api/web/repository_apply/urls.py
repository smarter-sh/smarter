"""
URL configuration of the Apply page's batch apply of a GitHub repository, in the web console's api.

The views, :mod:`smarter.apps.backoffice.api.web.repository_apply.views`, are mounted at
``/api/web/repository-apply/``, from :mod:`smarter.apps.backoffice.api.web.urls`, under the namespace
``api:web:repository_apply``:

- ``""``: start a batch apply, or list the user's runs.
- ``<run id>/``: one run, which the page polls.

These endpoints are part of Smarter's Django-React integration. See
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from django.urls import path

from smarter.apps.backoffice.api.web.repository_apply.views import (
    RepositoryApplyDetailView,
    RepositoryApplyView,
)
from smarter.apps.core.platform.api.namespaces import path_namespace
from smarter.common.utils import to_snake_case

app_name = "repository_apply"


class RepositoryApplyApiWebReverseNames:
    """
    Reverse view names of the Apply page's batch apply, in the web console's api.

    Example
    -------
    .. code-block:: python

        from smarter.lib.django.shortcuts import reverse

        url = reverse(f"{RepositoryApplyApiWebReverseNames.namespace}:{RepositoryApplyApiWebReverseNames.repository_apply}")
    """

    namespace = f"{path_namespace}:{app_name}"

    repository_apply = to_snake_case(RepositoryApplyView.__name__)
    repository_apply_detail = to_snake_case(RepositoryApplyDetailView.__name__)


urlpatterns = [
    path("", RepositoryApplyView.as_view(), name=RepositoryApplyApiWebReverseNames.repository_apply),
    path(
        "<int:run_id>/",
        RepositoryApplyDetailView.as_view(),
        name=RepositoryApplyApiWebReverseNames.repository_apply_detail,
    ),
]
