"""
The URLs of the Secrets' REST API, with which a program finds out which credentials the platform has.

An administrator's script might check every night whether a credential is about to expire. It reads these URLs, which
are mounted at ``/api/v1/secrets/``:

- ``/api/v1/secrets/``: every Secret in the user's accounts.
- ``/api/v1/secrets/<secret_id>/``: one Secret, by its numeric id.

Both return the metadata of a Secret, never its value. The views are in :mod:`smarter.apps.core.secret.api.v1.views`,
and refuse everyone but superusers. Smarter mounts the URLs only if ``smarter_settings.app_secret_enable`` is true.

The API is for reading. A Secret is created or changed with ``smarter apply``, and the web console has an API of its
own, :mod:`smarter.apps.core.secret.api.web`.
"""

from django.urls import path

from smarter.apps.core.secret.api.v1.views import SecretListView, SecretView
from smarter.apps.core.secret.const import namespace

app_name = namespace

urlpatterns = [
    path("", SecretListView.as_view(), name="secret_list_view"),
    path("<int:secret_id>/", SecretView.as_view(), name="secret_view"),
]
