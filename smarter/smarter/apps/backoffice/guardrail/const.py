"""Constants for the guardrail app."""

import os

from django.utils.translation import gettext_noop

namespace = "guardrail"
presentation_app_name = gettext_noop("Guardrail")
"""The app's name as people read it, e.g. in the Django admin.

Translated where it is shown.
"""

HERE = os.path.abspath(os.path.dirname(__file__))

TASK_NAME_PREFIX = "smarter.apps.guardrail.tasks"
"""
The start of every guardrail task's Celery name, e.g. ``smarter.apps.guardrail.tasks.purge_guardrail_events``.

Each task names itself with it, so that it keeps the name it had when Celery named it after its module, before the app
moved into ``smarter.apps.backoffice``: Celery Beat's schedule and the messages already waiting in Redis use that name.
"""
