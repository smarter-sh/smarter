"""
Smarter request mixin.

:class:`SmarterRequestMixin` is a helper class for the Django request object that resolves the known url
patterns of Smarter's LLMClients. Its key features are:

- lazy loading of the user, account, user profile and session_key.
- meta data for describing llmclient characteristics.
- session_key generation.
- url parsing and validation.
- url pattern recognition.
- logging.

The mixin is built in layers, one module each, and each layer subclasses the one before it:

1. :mod:`~smarter.apps.core.account.mixins.request.headers`: the request's headers.
2. :mod:`~smarter.apps.core.account.mixins.request.base`: the request, its user, and authentication.
3. :mod:`~smarter.apps.core.account.mixins.request.url`: the request's url.
4. :mod:`~smarter.apps.core.account.mixins.request.routes`: the LLMClient url patterns.
5. :mod:`~smarter.apps.core.account.mixins.request.body`: the request's body.
6. :mod:`~smarter.apps.core.account.mixins.request.session`: the prompt session and the client.
7. :mod:`~smarter.apps.core.account.mixins.request.mixin`: :class:`SmarterRequestMixin` itself.
"""

from .mixin import SmarterRequestMixin
from .routes import NAMED_URL_PATHS
from .url import STATIC_FILE_EXTENSIONS
from .utils import (
    SMARTER_REQUEST_CLASSES,
    SmarterRequestType,
    cached_property_names,
    should_log,
)

__all__ = [
    "NAMED_URL_PATHS",
    "SMARTER_REQUEST_CLASSES",
    "STATIC_FILE_EXTENSIONS",
    "SmarterRequestMixin",
    "SmarterRequestType",
    "cached_property_names",
    "should_log",
]
