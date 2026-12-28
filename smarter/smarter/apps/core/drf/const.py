"""
The constants of the API Keys app: its names, and the recommended maximum age of a key.

The longer a password is used, the more places it may have leaked to, so a key should be replaced now and then.
:data:`SMARTER_API_KEY_MAX_LIFETIME_DAYS` states how long is too long. It isn't enforced:
:mod:`smarter.apps.core.drf.middleware` logs a warning when an older key is used, and the key continues to work. A key
that must stop working on a certain date needs an expiry instead.

``namespace`` is the app's URL namespace, its Django label and the last part of its module's name.
:data:`presentation_app_name` is the name that people see.
"""

from django.utils.translation import gettext_noop

#: The app's url namespace and label.
namespace = "drf"
presentation_app_name = gettext_noop("API Keys")
"""
The name of the app that people see, e.g. in the Django admin.

It is marked for translation here, and translated where it is shown.
"""


SMARTER_API_KEY_MAX_LIFETIME_DAYS = 365 * 3
"""The age of an API key, in days, from which the middleware logs a warning when it is used: three years."""

API_KEY_LISTVIEW_CACHE_KIND = "SmarterAuthToken"
"""
The key under which the pages of the web console's API key list are cached.

The list's API caches its pages under this key, and every app whose models the list shows invalidates them by it. See
:mod:`smarter.apps.core.account.api.web.listview`.
"""
