"""
The Harness app's names.

- :data:`namespace` names the app in code: it is the last part of the app's module and its Django label.
- :data:`presentation_app_name` is the name that people read.

The limits and texts that the harness uses while it runs a prompt are in
:mod:`smarter.apps.backoffice.harness.base.const`.
"""

from django.utils.translation import gettext_noop

namespace = "harness"
"""The app's name in code: the last part of its module, ``smarter.apps.backoffice.harness``, and its Django label."""

presentation_app_name = gettext_noop("Harness")
"""The app's name as people read it, e.g. in the log.

Translated where it is shown.
"""

__all__ = ["namespace", "presentation_app_name"]
