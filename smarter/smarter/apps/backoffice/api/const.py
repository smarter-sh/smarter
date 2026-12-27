"""
The constants of the API app: its url namespace, its display name, and the prefix of its Celery tasks' names.

They are in a module of their own, which imports no model or view, so that the app's configuration and its tasks can
read them while Django starts.
"""

from django.utils.translation import gettext_noop

from smarter.apps.core.platform.api.namespaces import api_namespace

namespace = api_namespace
"""The namespace of the api's urls, ``api``, e.g. in the url name ``api:v1:cli:apply``."""

presentation_app_name = gettext_noop("API")
"""The app's name as people read it, e.g. in the Django admin.

It is translated where it is shown.
"""

TASK_NAME_PREFIX = "smarter.apps.api.tasks"
"""The start of every api task's Celery name, e.g. ``smarter.apps.api.tasks.apply_repository``."""
