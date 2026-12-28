"""
The visitor app's names, which must be the same wherever they are used.

- :data:`namespace` names the app's module and Django label.
- :data:`presentation_app_name` is the name that people read.
- :data:`TASK_NAME_PREFIX` begins the Celery name of each of the app's tasks.
- :data:`HERE` is the app's folder.

The module imports nothing from Smarter, so that any module of the app can import it without a circular import.
"""

import os

from django.utils.translation import gettext_noop

namespace = "visitor"
"""The app's name in code: the last part of its module, ``smarter.apps.backoffice.visitor``, and its Django label."""

presentation_app_name = gettext_noop("Visitor")
"""The app's name as people read it, e.g. in the Django admin.

Translated where it is shown.
"""
HERE = os.path.abspath(os.path.dirname(__file__))
"""The absolute path of the app's folder."""

TASK_NAME_PREFIX = "smarter.apps.visitor.tasks"
"""
The start of every visitor task's Celery name, e.g. ``smarter.apps.visitor.tasks.count_visitor_profile``.

Each task names itself with this prefix and its function's name, whatever its module, so that Celery Beat's schedule
and any message waiting in Redis keep working when a task moves to another module.
"""
