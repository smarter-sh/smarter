"""
The name and location of the Connection app.

The url configurations of the console and of both apis mount the app's urls under :data:`namespace`, and its Django app
configuration takes its name from it.
"""

import os

from django.utils.translation import gettext_noop

namespace = "connection"
"""The app's url namespace, and the last part of its Python path, ``smarter.apps.backoffice.connection``."""

presentation_app_name = gettext_noop("Connection")
"""The app's name as it is displayed, e.g. in the Django admin.

It is translated where it is displayed.
"""
HERE = os.path.abspath(os.path.dirname(__file__))
"""The absolute path of the folder that contains the app."""

DATA_PATH = HERE
"""The folder of the app's data files, which is the app's own folder."""
