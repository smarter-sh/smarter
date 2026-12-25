"""Constants for the orchestrator app."""

import os

from django.utils.translation import gettext_noop

namespace = "orchestrator"
presentation_app_name = gettext_noop("Orchestrator")

HERE = os.path.abspath(os.path.dirname(__file__))

STEP_USER_AGENT = "smarter-orchestrator"
"""The user agent of a step's Prompt session, which no browser opened, and on whose behalf a run's charges are made."""

REPORT_SOURCE = "orchestrator"
"""The ``smarter_source`` of the message with which Smarter has a conversation's LLMClient report a run."""

MAX_STEPS_AT_ONCE = 3
"""How many steps of one run are carried out at the same time, so that a run leaves workers free for everybody else."""

LOST_RUN_MINUTES = 35
"""After how many minutes without a change a run is given up.

Celery ends a task after 30 minutes, so by then the worker that carried the run out is gone.
"""

TASK_NAME_PREFIX = "smarter.apps.orchestrator.tasks"
"""
The start of every orchestrator task's Celery name, e.g. ``smarter.apps.orchestrator.tasks.execute_orchestration_run``.

The task was defined in the tasks package's ``__init__.py``, and is now in a module of it. It names itself with this
prefix and its function's name, because any message already waiting in Redis uses that name.
"""
