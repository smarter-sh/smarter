"""Smarter Journal constants."""

from django.utils.translation import gettext_noop

namespace = "journal"
presentation_app_name = gettext_noop("Journal")
"""The app's name as people read it, e.g. in the Django admin.

Translated where it is shown.
"""

TASK_NAME_PREFIX = "smarter.lib.journal.tasks"
"""
The start of every journal task's Celery name, e.g. ``smarter.lib.journal.tasks.create_journal_entry``.

Each task names itself with it, so that the name it had when the tasks were one module of ``smarter.lib.journal``,
which Celery Beat's schedule and the messages already waiting in Redis use, is kept.
"""
