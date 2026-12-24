"""Constants for the customdomain app."""

import os

from django.utils.translation import gettext_noop

namespace = "customdomain"
presentation_app_name = gettext_noop("Custom Domain")
"""The app's name as people read it, e.g. in the Django admin.

Translated where it is shown.
"""

HERE = os.path.abspath(os.path.dirname(__file__))

CUSTOM_DOMAIN_LISTVIEW_CACHE_KIND = "CustomDomain"
"""The Custom Domain list's name in the list view cache.

See :mod:`smarter.apps.core.account.api.web.listview`.
"""

CUSTOM_DOMAIN_LISTVIEW_CACHE_MODELS = (
    "customdomain.CustomDomain",
    "customdomain.CustomDomainDNS",
    "llmclient.LLMClient",
)
"""The models whose changes alter what the Custom Domain list shows: the domain, its DNS records, and the resources.

that serve on it.
"""

TASK_NAME_PREFIX = "smarter.apps.customdomain.tasks"
"""
The start of every customdomain task's Celery name, e.g. ``smarter.apps.customdomain.tasks.create_custom_domain_dns_record.create_custom_domain_dns_record``.

Each task names itself with it, so that it keeps the name it had when Celery named it after its module, before the app
moved into ``smarter.apps.core``: Celery Beat's schedule and the messages already waiting in Redis use that name.
"""
