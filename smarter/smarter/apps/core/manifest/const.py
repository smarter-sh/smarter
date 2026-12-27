"""
The Manifest app's names: its Django label, and the name that people read in the Django admin.

:mod:`smarter.apps.core.manifest.apps` reads them.
"""

from django.utils.translation import gettext_noop

namespace = "manifest"
presentation_app_name = gettext_noop("Manifest")
"""The app's name as people read it, e.g. in the Django admin.

Translated where it is shown.
"""
