"""Constants for the mcpclient app."""

import os

from django.utils.translation import gettext_noop

namespace = "mcpclient"
presentation_app_name = gettext_noop("MCPClient")

HERE = os.path.abspath(os.path.dirname(__file__))

TASK_NAME_PREFIX = "smarter.apps.mcpclient.tasks"
"""
The start of every mcpclient task's Celery name, e.g. ``smarter.apps.mcpclient.tasks.refresh_mcpclient``.

The tasks were defined in the package's ``__init__.py``, and are now in a module of it. Each task names itself with
this prefix and its function's name, because Celery Beat's schedule and any message already waiting in Redis use
those names.
"""
