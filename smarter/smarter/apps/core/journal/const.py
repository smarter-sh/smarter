"""
The constants of the Journal app: its names, and the prefix of its Celery tasks.

- ``namespace`` is the app's URL namespace, and the last part of its module's name. The REST API's URLs and its section
  of the OpenAPI document are named after it.
- :data:`presentation_app_name` is the name that people read.
- :data:`TASK_NAME_PREFIX` begins the name of each of the app's Celery tasks. It is older than the app's present
  location, and must stay as it is, because Celery finds a task by its name.
"""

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
