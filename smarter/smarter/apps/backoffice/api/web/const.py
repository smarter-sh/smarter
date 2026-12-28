"""
Provides the url namespace of the web console's api, mounted at ``/api/web/``.

It repeats the name that :mod:`smarter.apps.core.platform.api.namespaces` defines, so that
:mod:`smarter.apps.backoffice.api.web.urls` imports it from its own app's ``const``, as every ``urls`` module does.
"""

from smarter.apps.core.platform.api.namespaces import web_namespace

namespace = web_namespace
"""The url namespace of the web console's api, mounted at ``/api/web/``."""
