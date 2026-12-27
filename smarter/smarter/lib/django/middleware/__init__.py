"""
Django middleware for security, CORS and the format of responses.

Middleware processes every request before the view, and every response after it. The classes in this package don't
depend on any app. Those that need the user or an LLMClient are in the corresponding app, e.g.
:mod:`smarter.apps.core.account.middleware`.

- :class:`SmarterBlockSensitiveFilesMiddleware` rejects requests for files such as ``/.env``, which vulnerability
  scanners send.
- :class:`SmarterBlockExcessive404Middleware` blocks clients that request many URLs that don't exist.
- :class:`~smarter.lib.django.middleware.edge_origin.SmarterEdgeOriginMiddleware` rejects requests that bypass the
  firewall.
- :class:`SmarterCorsMiddleware` permits other websites to call the api from a browser.
- :class:`SmarterJsonErrorMiddleware` converts error pages to JSON for clients that request it.
- :class:`HTMLMinifyMiddleware` removes the comments from HTML pages.

Most of them can be enabled and disabled with a waffle switch, without a deployment. ``MIDDLEWARE`` in
:mod:`smarter.settings.base.apps` determines their order. All classes support both sync and async mode, see
:class:`~smarter.common.mixins.SmarterMiddlewareMixin`.
"""

from .cors import SmarterCorsMiddleware
from .excessive_404 import SmarterBlockExcessive404Middleware
from .html_minify import HTMLMinifyMiddleware
from .json import SmarterJsonErrorMiddleware
from .sensitive_files import SmarterBlockSensitiveFilesMiddleware

__all__ = [
    "SmarterCorsMiddleware",
    "SmarterBlockSensitiveFilesMiddleware",
    "SmarterBlockExcessive404Middleware",
    "HTMLMinifyMiddleware",
    "SmarterJsonErrorMiddleware",
]
