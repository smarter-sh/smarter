"""
The Platform app's name, for Django and for people.

``namespace`` is the last part of the app's module, from which :mod:`smarter.apps.core.platform.apps` builds the app's
name. :data:`presentation_app_name` is the name that a person reads.
"""

from django.utils.translation import gettext_noop

namespace = "platform"
presentation_app_name = gettext_noop("Platform")
"""The app's name as people read it, e.g. in the Django admin.

Translated where it is shown.
"""
