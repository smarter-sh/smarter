"""
Provides the names of the web console's backend.

They are its url namespace, its display name, and the prefix of its tasks' names. The constants of the dashboard page
are in :mod:`smarter.apps.backoffice.console.dashboard.const`, and those of the terminal in
:mod:`smarter.apps.backoffice.console.views.terminal_emulator.api.const`.
"""

from django.utils.translation import gettext_noop

namespace = "console"
"""The app's label, and the namespace of its endpoints in the web console's api, ``/api/web/console/``."""

presentation_app_name = gettext_noop("Web Console")
"""The app's name as people read it, e.g. in the Django admin.

Translated where it is shown.
"""

TASK_NAME_PREFIX = "smarter.apps.dashboard.tasks"
"""
The start of every task's Celery name, e.g. ``smarter.apps.dashboard.tasks.refresh_slack_activity``.

Each task names itself with this prefix and its function's name, whatever its module, because Celery Beat's schedule
sends it by that name. It keeps the app's former name, ``dashboard``, so that the schedule and the messages that were
already queued still match.
"""
