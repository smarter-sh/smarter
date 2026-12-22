"""Cross-Origin Resource Sharing (CORS) settings, for django-cors-headers and SmarterCorsMiddleware."""

from corsheaders.defaults import default_headers

CORS_ALLOW_ALL_ORIGINS = False
"""
A boolean that determines whether to allow all origins to make cross-site HTTP requests.

Smarter defaults this to False and uses CORS_ALLOWED_ORIGIN_REGEXES to restrict allowed origins.
See smarter.lib.django.middleware.cors.SmarterCorsMiddleware.

This affects the Access-Control-Allow-Origin header in responses to cross-site requests. It
affects the behavior for smarter-prompt React frontend applications making requests to the Smarter API.

Modifications to this will require comensurate changes to the CORS headers sent by
a Smarter Prompt host (e.g. AWS CloudFront distribution) to avoid CORS errors in browsers.

See `React Integration <https://docs.smarter.sh/smarter-framework/developer-reference/react-integration.html>`__
"""

CORS_ALLOW_HEADERS = list(default_headers) + [
    "x-api-key",
    "accept-encoding",
    "dnt",
    "origin",
]
"""
A list of non-standard HTTP headers that are allowed in cross-site HTTP requests.

Smarter
Prompt frontends pass the Smarter API key in the 'x-api-key' header.

See `React Integration <https://docs.smarter.sh/smarter-framework/developer-reference/react-integration.html>`__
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
A boolean that determines whether to allow cookies to be included in cross-site HTTP requests.

Smarter defaults this to True to allow session cookies to be sent by smarter-prompt React frontends.

See `React Integration <https://docs.smarter.sh/smarter-framework/developer-reference/react-integration.html>`__
"""
CORS_ALLOWED_ORIGIN_REGEXES = [
    r"^https?://[\w-]+\.(\d+-\d+-\d+)\.api\.localhost:\d+$",
    r"^https?://[\w-]+\.localhost:\d+$",
    r"^https?://[\w-]\.api\.localhost:\d+$",
]
"""
A list of regular expressions representing the origins that are allowed to make cross-site HTTP requests.

Smarter uses this setting to restrict allowed origins for CORS requests from smarter-prompt React frontends.

See `React Integration <https://docs.smarter.sh/smarter-framework/developer-reference/react-integration.html>`__
"""

CORS_ALLOWED_ORIGINS: list[str] = []
"""
A list of origins that are allowed to make cross-site HTTP requests.

This is initialized here as an empty list
because base_aws.py and other environment-specific settings files will append to this list based on derived
settings values in smarter_settings.

See `React Integration <https://docs.smarter.sh/smarter-framework/developer-reference/react-integration.html>`__
"""
