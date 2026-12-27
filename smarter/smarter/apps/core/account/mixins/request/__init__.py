"""
SmarterRequestMixin: what a request says about its sender, its LLMClient and its prompt session.

The same LLMClient can be reached through several kinds of URL: its own host, the web console's workbench, the REST API
and the CLI's API. The views and brokers that handle these requests need the same facts from each, whatever the URL
looks like. :class:`SmarterRequestMixin` extracts them.

**What it provides**

- **The identity**: the user, the account and the user profile, resolved when they are first read.
- **The URL**: its parts, and which kind of Smarter URL it is.
- **The LLMClient**: the id or the name that the URL contains.
- **The body**: parsed as JSON or YAML.
- **The prompt session**: the session key that the request carries, or a new one.

**How it works**

The mixin is built in layers, one module each, and each layer subclasses the one before it:

1. :mod:`~smarter.apps.core.account.mixins.request.headers`: the request's headers.
2. :mod:`~smarter.apps.core.account.mixins.request.base`: the request, its user, and authentication.
3. :mod:`~smarter.apps.core.account.mixins.request.url`: the request's url.
4. :mod:`~smarter.apps.core.account.mixins.request.routes`: the LLMClient url patterns.
5. :mod:`~smarter.apps.core.account.mixins.request.body`: the request's body.
6. :mod:`~smarter.apps.core.account.mixins.request.session`: the prompt session and the client.
7. :mod:`~smarter.apps.core.account.mixins.request.mixin`: :class:`SmarterRequestMixin` itself.

:mod:`~smarter.apps.core.account.mixins.request.utils` has the helpers that the layers share. For example, for a request
to a deployed LLMClient:

.. code-block:: python

    # GET http://example.3141-5926-5359.api.localhost:9357/config/
    request_mixin = SmarterRequestMixin(request)
    request_mixin.is_llmclient_named_url          # True
    request_mixin.smarter_request_llmclient_name  # 'example'
    request_mixin.url_account_number              # '3141-5926-5359'
    request_mixin.is_config                       # True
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
