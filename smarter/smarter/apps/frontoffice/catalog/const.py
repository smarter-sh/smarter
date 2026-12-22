"""Constants for the catalog app."""

import os

from django.utils.translation import gettext_noop

namespace = "catalog"
presentation_app_name = gettext_noop("Catalog")
"""The app's name as people read it, e.g. in the Django admin.

Translated where it is shown.
"""

HERE = os.path.abspath(os.path.dirname(__file__))

TASK_NAME_PREFIX = "smarter.apps.catalog.tasks"
"""The prefix of the Celery names of the app's tasks, e.g. ``smarter.apps.catalog.tasks.load_catalog_task``."""
