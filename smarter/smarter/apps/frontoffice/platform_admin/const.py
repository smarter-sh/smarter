"""The platform_admin app's constants: its name, as code and as people read it."""

from django.utils.translation import gettext_noop

namespace = "platform_admin"
"""The app's label."""

presentation_app_name = gettext_noop("Platform Admin")
"""The app's name as people read it, e.g. in the Django admin.

Translated where it is shown.
"""
