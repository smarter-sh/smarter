"""Constants of the vectorsearch app: its url namespace, its display name and its folder."""

import os

from django.utils.translation import gettext_noop

namespace = "vectorsearch"
"""The app's Django label, and the namespace of its urls."""

presentation_app_name = gettext_noop("Vectorsearch")
"""
The app's display name, e.g. in the Django admin.

It is marked for translation here, and translated where it is displayed.
"""

HERE = os.path.abspath(os.path.dirname(__file__))
"""The absolute path of the app's folder."""
