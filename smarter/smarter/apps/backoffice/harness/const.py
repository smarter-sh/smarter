"""Constants for the harness app."""

from django.utils.translation import gettext_noop

namespace = "harness"
presentation_app_name = gettext_noop("Harness")
"""The app's name as people read it, e.g. in the log.

Translated where it is shown.
"""

__all__ = ["namespace", "presentation_app_name"]
