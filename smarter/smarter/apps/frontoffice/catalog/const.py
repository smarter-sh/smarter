"""The Catalog app's constants: its name, as code and as people read it, and the prefix of its Celery tasks' names."""

import os

from django.utils.translation import gettext_noop

namespace = "catalog"
"""The app's label, which is also the namespace of its urls."""

presentation_app_name = gettext_noop("Catalog")
"""The app's name as people read it, e.g. in the Django admin.

Translated where it is shown.
"""

HERE = os.path.abspath(os.path.dirname(__file__))
"""The app's folder."""

TASK_NAME_PREFIX = "smarter.apps.catalog.tasks"
"""The prefix of the Celery names of the app's tasks, e.g. ``smarter.apps.catalog.tasks.load_catalog_task``."""
