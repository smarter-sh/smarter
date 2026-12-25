"""Account constants."""

from datetime import timedelta

from django.utils.translation import gettext_noop

namespace = "account"
presentation_app_name = gettext_noop("Account")
"""The app's name as people read it, e.g. in the Django admin.

Translated where it is shown.
"""
SLACK_INVITATION_EMAIL_DELAY = timedelta(days=2)
"""How long after its welcome email an account contact is sent the Slack invitation email."""

DEFAULT_API_KEY_WEEKS = 8
"""How long a student's API key works, unless ``create_user --api_key_weeks`` says otherwise: about as long as a course."""

MAX_NEW_ACCOUNTS = 50
"""The most accounts that one request of the web console's Add New Account page may check or create."""

MAX_NEW_USERS = 50
"""The most users that one request of the web console's Add New User page may check or add."""

TASK_NAME_PREFIX = "smarter.apps.account.tasks"
"""
The start of every account task's Celery name, e.g. ``smarter.apps.account.tasks.create_charge``.

The tasks were one module, ``tasks.py``, and are now a package of modules. Each task names itself with this prefix and
its function's name, whatever its module, because Celery Beat's schedule and any message already waiting in Redis use
those names.
"""
