"""Constants for the orchestrator app."""

import os

from django.utils.translation import gettext_noop

namespace = "orchestrator"
presentation_app_name = gettext_noop("Orchestrator")

HERE = os.path.abspath(os.path.dirname(__file__))

STEP_USER_AGENT = "smarter-orchestrator"
"""The user agent of a step's Prompt session, which no browser opened, and on whose behalf a run's charges are made."""

TASK_NAME_PREFIX = "smarter.apps.orchestrator.tasks"
"""
The start of every orchestrator task's Celery name, e.g. ``smarter.apps.orchestrator.tasks.execute_orchestration_run``.

The task was defined in the tasks package's ``__init__.py``, and is now in a module of it. It names itself with this
prefix and its function's name, because any message already waiting in Redis uses that name.
"""
