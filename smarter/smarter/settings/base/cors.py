"""
Cross-Origin Resource Sharing (CORS) settings: which other origins may call the platform from a browser.

A browser lets the JavaScript of a page read a response from another origin only if the response permits it with
``Access-Control-*`` headers. Smarter needs this because a deployed LLMClient's chat, which can be embedded in any web
page, and the web console call the platform from different hosts.

django-cors-headers reads these settings, through :class:`smarter.lib.django.middleware.cors.SmarterCorsMiddleware`. The
values here are those of the local environment. The module of each other environment adds the environment's hosts.

CORS doesn't protect the platform from requests of other programs. Authentication does.

See: https://github.com/adamchainz/django-cors-headers and
:doc:`/smarter-framework/developer-reference/react-integration`
"""

from corsheaders.defaults import default_headers

CORS_ALLOW_ALL_ORIGINS = False
"""
Permit only the origins in :data:`CORS_ALLOWED_ORIGINS` and :data:`CORS_ALLOWED_ORIGIN_REGEXES`.

True would let any web page read responses that depend on the user's session, because :data:`CORS_ALLOW_CREDENTIALS` is
True.
"""

CORS_ALLOW_HEADERS = list(default_headers) + [
    "x-api-key",
    "accept-encoding",
    "dnt",
    "origin",
]
"""
The request headers that a page of another origin may send.

They are the defaults of django-cors-headers, some additional standard headers, and the custom headers of the web
console and Smarter Chat, which are appended below. A browser refuses to send a request with any other custom header.
When a client begins to send a new header, add it here.
"""

# The web console's custom headers. See smarter-sh/smarter-console's packages/smarter-common/src/lib/django.tsx
CORS_ALLOW_HEADERS += [
    "x-smarter-client",
    "x-smarter-clientversion",
    "x-smarter-clienttype",
    "x-smarter-requestid",
    "x-smarter-capabilities",
    # the token of an LLMClient's user. See smarter.apps.frontoffice.llmclient.end_users.
    "x-smarter-user-token",
    # the random id of a visitor who agreed to be profiled. See smarter.apps.backoffice.visitor.visitors.
    "x-smarter-visitor",
]

CORS_ALLOW_CREDENTIALS = True
"""
Permit requests from the allowed origins to include cookies, e.g. the session cookie.

It applies only to allowed origins. The ``SameSite`` attribute of a cookie additionally restricts when the browser sends
it.
"""
CORS_ALLOWED_ORIGIN_REGEXES = [
    r"^https?://[\w-]+\.(\d+-\d+-\d+)\.api\.localhost:\d+$",
    r"^https?://[\w-]+\.localhost:\d+$",
    r"^https?://[\w-]+\.api\.localhost:\d+$",
]
"""
Regular expressions for the origins that may send cross-origin requests.

Expressions are necessary because each deployed LLMClient has a host of its own. The first one matches
``<name>.<account number>.api.localhost:<port>``, and the others match the subdomains of ``localhost`` and of
``api.localhost``. The values are those of the local environment, and every other
environment replaces them.
"""

CORS_ALLOWED_ORIGINS: list[str] = []
"""
The origins that may send cross-origin requests, e.g. ``https://platform.example.com``.

The list is empty here. The module of each environment adds the hosts of the console, the api and the CDN.
"""
