"""Constants of the platform_admin app."""

from django.utils.translation import gettext_noop

namespace = "platform_admin"
presentation_app_name = gettext_noop("Platform Admin")
"""The app's name as people read it, e.g. in the Django admin.

Translated where it is shown.
"""

TASK_NAME_PREFIX = "smarter.apps.account.tasks"
"""
The start of every platform_admin task's Celery name, e.g. ``smarter.apps.account.tasks.check_llm_prices``.

The tasks were the account app's, and keep the names that they had there, because Celery Beat's schedule and any
message already waiting in Redis use those names.
"""
