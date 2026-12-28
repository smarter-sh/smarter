"""
Constants of the customdomain app: the names by which other parts of the platform find it.

Three of the platform's mechanisms refer to the app by a string instead of an import: Django's URL reversing, the
cache of the web console's lists, and Celery. Each string is defined once here, because a different spelling in two
places would fail without an error, for example as a list that never shows a change.

- ``namespace`` is the app's URL namespace, and ``presentation_app_name`` the name that people see.
- The ``CUSTOM_DOMAIN_LISTVIEW_CACHE_*`` constants determine which changes make the cached pages of the console's
  Custom Domain list stale.
- ``TASK_NAME_PREFIX`` begins the name of each of the app's Celery tasks. It must not change. Celery finds a task by
  its registered name, and messages that are already queued contain the name.
"""

import os

from django.utils.translation import gettext_noop

namespace = "customdomain"
presentation_app_name = gettext_noop("Custom Domain")
"""
The name of the app that people see, e.g. in the Django admin.

``gettext_noop`` marks it for translation. The code that displays the name translates it.
"""

HERE = os.path.abspath(os.path.dirname(__file__))

CUSTOM_DOMAIN_LISTVIEW_CACHE_KIND = "CustomDomain"
"""
The key under which the pages of the web console's Custom Domain list are cached.

The list's API caches its pages under this key, and the app's receivers invalidate them by it. Both must use the same
value, or the list shows stale rows. See :mod:`smarter.apps.core.account.api.web.listview`.
"""

CUSTOM_DOMAIN_LISTVIEW_CACHE_MODELS = (
    "customdomain.CustomDomain",
    "customdomain.CustomDomainDNS",
)
"""
The app's models whose rows the Custom Domain list shows: the domain and its DNS records.

Saving or deleting a row of any of them invalidates the list's cached pages. The LLMClient app connects
its own model, because the list also shows the LLMClient that uses a domain. A model that is added to the list's
serializer must be connected in the same way, or the list shows its old data until the cache expires.
"""

TASK_NAME_PREFIX = "smarter.apps.customdomain.tasks"
"""
The first part of the name under which Celery registers each of the app's tasks.

For example, the task that registers a domain is
``smarter.apps.customdomain.tasks.register_custom_domain.register_custom_domain``. Celery would otherwise name a task
after its module. The app has since moved into ``smarter.apps.core``, and the prefix keeps the names that the tasks
had before, because Celery Beat's schedule and the messages that are waiting in Redis contain them. Changing the
prefix would make those tasks unknown to the workers.
"""
