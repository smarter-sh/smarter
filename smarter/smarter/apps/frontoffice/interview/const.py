"""The Interview app's names: its url namespace, its name as people read it, and the prefix of its Celery tasks."""

import os

from django.utils.translation import gettext_noop

namespace = "interview"
presentation_app_name = gettext_noop("Interview")
"""The app's name as people read it, e.g. in the Django admin.

Translated where it is shown.
"""

HERE = os.path.abspath(os.path.dirname(__file__))

TASK_NAME_PREFIX = "smarter.apps.interview.tasks"
"""The prefix of the Celery name of each of the app's tasks: ``smarter.apps.interview.tasks.<function>``."""
