"""Constants of the visitor app."""

import os

from django.utils.translation import gettext_noop

namespace = "visitor"
presentation_app_name = gettext_noop("Visitor")
"""The app's name as people read it, e.g. in the Django admin.

Translated where it is shown.
"""
HERE = os.path.abspath(os.path.dirname(__file__))

TASK_NAME_PREFIX = "smarter.apps.visitor.tasks"
"""
The start of every visitor task's Celery name, e.g. ``smarter.apps.visitor.tasks.count_visitor_profile``.

Each task names itself with this prefix and its function's name, whatever its module, so that Celery Beat's schedule
and any message waiting in Redis keep working when a task moves to another module.
"""
