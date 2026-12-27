"""
Constants of the secret app: the names by which code and people know it.

- ``namespace`` is the name for code. It is the app's URL namespace, with which a page's URL is reversed, and the last
  part of its Django app name, ``smarter.apps.core.secret``.
- ``presentation_app_name`` is the name for people, which the Django admin shows. It is marked for translation here,
  and translated where it is shown.
- ``HERE`` is the app's folder.
"""

import os

from django.utils.translation import gettext_noop

namespace = "secret"
presentation_app_name = gettext_noop("Secret")
"""The name of the app that people see, for example in the Django admin.

It is translated where it is shown.
"""
HERE = os.path.abspath(os.path.dirname(__file__))
