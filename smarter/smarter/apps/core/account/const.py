"""
The constants of the Account app: its names, and the limits and delays that more than one of its modules uses.

Most of them are decisions about how the platform treats people, which someone may want to find and change:

- **For new contacts**: :data:`SLACK_INVITATION_EMAIL_DELAY` leaves two days between the welcome email and the
  invitation to the Slack community, so that a new user doesn't receive both at once.
- **For students**: :data:`DEFAULT_API_KEY_WEEKS` lets a student's API key expire at about the end of the course.
- **For administrators**: :data:`MAX_NEW_ACCOUNTS` and :data:`MAX_NEW_USERS` limit how many accounts or users one
  request of the web console may create.

The others are names: ``namespace`` for the app's URLs, ``presentation_app_name`` for the Django admin, and
:data:`TASK_NAME_PREFIX` for the Celery tasks.

The module imports nothing from the rest of the app, so any module can import it, the models included, without a
circular import.
"""

from datetime import timedelta

from django.utils.translation import gettext_noop

namespace = "account"
presentation_app_name = gettext_noop("Account")
"""The app's name as people read it, e.g. in the Django admin.

It is translated where it is shown.
"""
SLACK_INVITATION_EMAIL_DELAY = timedelta(days=2)
"""The time between a contact's welcome email and their Slack invitation email."""

DEFAULT_API_KEY_WEEKS = 8
"""
The lifetime of a student's API key, in weeks, unless ``create_user --api_key_weeks`` gives another.

Eight weeks is about the length of a course.
"""

MAX_NEW_ACCOUNTS = 50
"""The largest number of accounts that one request of the web console's Add New Account page may check or create."""

MAX_NEW_USERS = 50
"""The largest number of users that one request of the web console's Add New User page may check or add."""

TASK_NAME_PREFIX = "smarter.apps.account.tasks"
"""
The start of the Celery name of every account task, e.g. ``smarter.apps.account.tasks.create_charge``.

Each task's name is this prefix and its function's name, whichever module of the ``tasks`` package it is in. The prefix
is not the package's path, and must not change: Celery Beat's schedule uses these names, and so do the messages that
wait in Redis during a deployment.
"""
