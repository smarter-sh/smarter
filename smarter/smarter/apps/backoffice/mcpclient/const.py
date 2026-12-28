"""
The constants of the mcpclient app: its names, its directory, and the prefix of its Celery tasks' names.

The settings and limits of an MCPClient manifest are in
:mod:`smarter.apps.backoffice.mcpclient.manifest.models.mcpclient.const`.
"""

import os

from django.utils.translation import gettext_noop

namespace = "mcpclient"
"""The app's Django label, and the namespace of its urls."""

presentation_app_name = gettext_noop("MCPClient")
"""The app's name, as the web console shows it."""

HERE = os.path.abspath(os.path.dirname(__file__))
"""The app's directory."""

TASK_NAME_PREFIX = "smarter.apps.mcpclient.tasks"
"""
The start of every mcpclient task's Celery name, e.g. ``smarter.apps.mcpclient.tasks.refresh_mcpclient``.

The tasks were defined in the package's ``__init__.py``, and are now in a module of it. Each task names itself with
this prefix and its function's name, because Celery Beat's schedule and any message already waiting in Redis use
those names.
"""
