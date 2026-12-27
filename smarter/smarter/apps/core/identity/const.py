"""
Constants of the Identity app: its names.

``namespace`` is the last part of the app's Python path, from which :mod:`smarter.apps.core.identity.apps` builds the
name by which Django knows the app. ``presentation_app_name`` is the name that people see, which is marked for
translation here, and translated where it is shown.

The app has no pages or URLs of its own, so it needs no others.
"""

from django.utils.translation import gettext_noop

namespace = "identity"
presentation_app_name = gettext_noop("Identity")
"""
The name of the app that people see, e.g. in the Django admin.

It is marked for translation here, and translated where it is shown.
"""
