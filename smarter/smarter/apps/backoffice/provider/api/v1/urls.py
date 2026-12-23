"""
The routes of the Provider app's REST api, version 1, mounted at ``/api/v1/providers/``.

``smarter.apps.backoffice.api.v1.urls`` includes them. They are reads, for an authenticated user, of the Providers and
models that the user may read (the views are in :mod:`smarter.apps.backoffice.provider.api.v1.views.provider`):

- ``/api/v1/providers/``: the Providers, as a list;
- ``/api/v1/providers/<name>/``: one Provider;
- ``/api/v1/providers/<name>/models/``: the Provider's models;
- ``/api/v1/providers/<name>/models/<model_name>/``: one of its models.

A Provider is written through its manifest, with the cli api's apply, never through these routes. The OpenAPI
document describes them (``smarter.apps.backoffice.api.v1.contract``).
"""

from django.urls import path

from .const import namespace
from .views.provider import (
    ProviderApiViewSet,
    ProviderModelApiViewSet,
    ProviderModelsApiViewSet,
    ProvidersApiViewSet,
)

app_name = namespace

urlpatterns = [
    path("", ProvidersApiViewSet.as_view(), name="providers_list"),
    path("<str:name>/", ProviderApiViewSet.as_view(), name="provider_detail"),
    path("<str:name>/models/", ProviderModelsApiViewSet.as_view(), name="provider_models_list"),
    path(
        "<str:name>/models/<str:model_name>/",
        ProviderModelApiViewSet.as_view(),
        name="provider_model_detail",
    ),
]
