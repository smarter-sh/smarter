"""Constants for the API app."""

from django.utils.translation import gettext_noop

from smarter.apps.core.platform.api.namespaces import api_namespace

namespace = api_namespace
presentation_app_name = gettext_noop("API")
"""The app's name as people read it, e.g. in the Django admin.

Translated where it is shown.
"""

TASK_NAME_PREFIX = "smarter.apps.api.tasks"
"""The start of every api task's Celery name, e.g. ``smarter.apps.api.tasks.apply_repository``."""
