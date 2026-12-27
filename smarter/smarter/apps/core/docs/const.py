"""
The Docs app's names: one for its URLs, and one for people.

``namespace`` distinguishes the names of the documentation pages' URLs from those of other apps, as in
``docs:example_manifests``. :mod:`smarter.apps.core.docs.urls` registers the pages with it, and code that links to them,
such as the web console's documentation menu, looks them up by it. It is also the last part of the app's Python path,
from which :mod:`smarter.apps.core.docs.apps` builds the app's name.

``presentation_app_name`` is what people read, e.g. in the Django admin, in their own language.
"""

from django.utils.translation import gettext_noop

namespace = "docs"
presentation_app_name = gettext_noop("Docs")
"""
The app's display name, e.g. in the Django admin.

It is translated where it is displayed.
"""
