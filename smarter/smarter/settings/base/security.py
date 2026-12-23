"""Security settings: the CSRF and session cookies, the TLS proxy header, and the silenced security checks."""

from smarter.common.conf import smarter_settings

# -------------------------------
# Cross Site Request Forgery (CSRF) settings
# -------------------------------
CSRF_COOKIE_SECURE = False
"""
A boolean that determines whether the CSRF cookie should be marked as "secure".

False here, for local development over plain ``http://localhost``, where a browser would drop a
secure cookie. ``smarter.settings.base_aws`` sets it to True.

A proxy that terminates TLS doesn't get in the way. Django adds the ``Secure`` attribute to the
cookie whether or not it sees the request as secure, and the browser enforces it against the url it
loaded, which is ``https://``. The web console's JavaScript can still read the cookie: ``Secure``
only keeps it off plain HTTP connections.

See:

- `Django reference: <https://docs.djangoproject.com/en/6.0/ref/settings/#csrf-cookie-secure>`__
- `Smarter Prompt: <https://github.com/smarter-sh/smarter-prompt/README.md>`__
- `React Integration <https://docs.smarter.sh/smarter-framework/developer-reference/react-integration.html>`__
"""

CSRF_COOKIE_NAME = "csrftoken"
"""
The name of the CSRF cookie.

Default is 'csrftoken'. This is a placeholder for Smarter-specific
functionality in smarter.apps.core.account.middleware.csrf.SmarterCsrfViewMiddleware.

See:

- https://docs.djangoproject.com/en/6.0/ref/settings/#csrf-cookie-name
- `Smarter Prompt: <https://github.com/smarter-sh/smarter-prompt/README.md>`__
- `React Integration <https://docs.smarter.sh/smarter-framework/developer-reference/react-integration.html>`__
"""

CSRF_COOKIE_SAMESITE = "lax"
"""
The value for the SameSite flag on the CSRF cookie.

Default is 'Lax'. Smarters needs
this to be 'Lax' to support cross-site requests from smarter-prompt React frontends.

See:

- https://docs.djangoproject.com/en/6.0/ref/settings/#csrf-cookie-samesite
- `Smarter Prompt: <https://github.com/smarter-sh/smarter-prompt/README.md>`__
- `React Integration <https://docs.smarter.sh/smarter-framework/developer-reference/react-integration.html>`__
"""

CSRF_COOKIE_AGE = 60 * 60 * 24
"""
The age of the CSRF cookie, in seconds.

Default is 60 * 60 * 24 (1 day). This is a placeholder
for Smarter-specific functionality in smarter.apps.core.account.middleware.csrf.SmarterCsrfViewMiddleware.
The default value should be sufficient for most use cases, unless your use case involves
e-commerce checkouts that need a shorter CSRF token lifetime.

See:

- https://docs.djangoproject.com/en/6.0/ref/settings/#csrf-cookie-age
- `Smarter Prompt: <https://github.com/smarter-sh/smarter-prompt/README.md>`__
- `React Integration <https://docs.smarter.sh/smarter-framework/developer-reference/react-integration.html>`__
"""

CSRF_COOKIE_DOMAIN = smarter_settings.environment_platform_domain
"""
The domain to use for the CSRF cookie.

This is set to the Smarter platform domain derived
from smarter_settings.

See:

- https://docs.djangoproject.com/en/6.0/ref/settings/#csrf-cookie-domain
- `Smarter Prompt: <https://github.com/smarter-sh/smarter-prompt/README.md>`__
- `React Integration <https://docs.smarter.sh/smarter-framework/developer-reference/react-integration.html>`__
- smarter_settings.environment_platform_domain
"""

CSRF_COOKIE_PATH = "/"
"""
The path to use for the CSRF cookie.

Default is '/'.

See:

- https://docs.djangoproject.com/en/6.0/ref/settings/#csrf-cookie-path
- `Smarter Prompt: <https://github.com/smarter-sh/smarter-prompt/README.md>`__
- `React Integration <https://docs.smarter.sh/smarter-framework/developer-reference/react-integration.html>`__
"""

CSRF_COOKIE_HTTPONLY = False
"""
A boolean that determines whether the CSRF cookie should be marked as "HttpOnly".

Default is False
because the smarter-prompt React frontend needs to read the CSRF cookie value via JavaScript to
include it in the 'X-CSRFToken' header of HTTP requests.

See:

- https://docs.djangoproject.com/en/6.0/ref/settings/#csrf-cookie-httponly
- `Smarter Prompt: <https://github.com/smarter-sh/smarter-prompt/README.md>`__
- `React Integration <https://docs.smarter.sh/smarter-framework/developer-reference/react-integration.html>`__
"""

CSRF_HEADER_NAME = "HTTP_X_CSRFTOKEN"
"""
The name of the HTTP header that carries the CSRF token value.

Default is 'HTTP_X_CSRFTOKEN',
which corresponds to the 'X-CSRFToken' header sent by smarter-prompt React frontends.

See:

- https://docs.djangoproject.com/en/6.0/ref/settings/#csrf-header-name
- `Smarter Prompt: <https://github.com/smarter-sh/smarter-prompt/README.md>`__
- `React Integration <https://docs.smarter.sh/smarter-framework/developer-reference/react-integration.html>`__
"""

CSRF_TRUSTED_ORIGINS = [
    smarter_settings.environment_platform_domain,
    smarter_settings.environment_api_domain,
]
"""
A list of trusted origins for cross-site request forgery protection.

This is initialized
here with the Smarter platform and API domains derived from smarter_settings.

See:

- https://docs.djangoproject.com/en/6.0/ref/settings/#csrf-trusted-origins
- `Smarter Prompt: <https://github.com/smarter-sh/smarter-prompt/README.md>`__
- `React Integration <https://docs.smarter.sh/smarter-framework/developer-reference/react-integration.html>`__
- smarter_settings.environment_platform_domain
- smarter_settings.environment_api_domain
"""

CSRF_USE_SESSIONS = False
"""
A boolean that determines whether to store the CSRF token in the user session instead of.

a cookie. Default is False because smarter-prompt React frontends rely on the CSRF cookie.

See:

- https://docs.djangoproject.com/en/6.0/ref/settings/#csrf-use-sessions
- `Smarter Prompt: <https://github.com/smarter-sh/smarter-prompt/README.md>`__
- `React Integration <https://docs.smarter.sh/smarter-framework/developer-reference/react-integration.html>`__
"""

# -------------------------------
# Django session settings
# -------------------------------
# Whether to set the flag restricting cookie leaks on cross-site requests.
# This can be 'Lax', 'Strict', 'None', or False to disable the flag.
SESSION_COOKIE_SAMESITE = "lax"
"""
The value for the SameSite flag on the session cookie.

Default is 'Lax'. Smarters needs
this to be 'Lax' to support cross-site requests from smarter-prompt React frontends.

See:

- https://docs.djangoproject.com/en/6.0/ref/settings/#session-cookie-samesite
- `Smarter Prompt: <https://github.com/smarter-sh/smarter-prompt/README.md>`__
- `React Integration <https://docs.smarter.sh/smarter-framework/developer-reference/react-integration.html>`__
"""

SESSION_COOKIE_SECURE = False
"""
A boolean that determines whether the session cookie should be marked as "secure".

False here, for local development over plain ``http://localhost``, where a browser would drop a
secure cookie. ``smarter.settings.base_aws`` sets it to True. A proxy that terminates TLS doesn't get
in the way: see ``CSRF_COOKIE_SECURE``.

See:

- `Django reference: <https://docs.djangoproject.com/en/6.0/ref/settings/#session-cookie-secure>`__
- `Smarter Prompt: <https://github.com/smarter-sh/smarter-prompt/README.md>`__
- `React Integration <https://docs.smarter.sh/smarter-framework/developer-reference/react-integration.html>`__
"""

SESSION_COOKIE_NAME = "sessionid"
"""
The name of the session cookie.

Default is 'sessionid'. This is a placeholder for Smarter-specific
functionality in smarter.apps.backoffice.prompt.views.PromptWorkbenchView.

See:

- https://docs.djangoproject.com/en/6.0/ref/settings/#session-cookie-name
- `Smarter Prompt: <https://github.com/smarter-sh/smarter-prompt/README.md>`__
- `React Integration <https://docs.smarter.sh/smarter-framework/developer-reference/react-integration.html>`__
"""

SESSION_COOKIE_AGE = 1209600 * 2
"""
The age of the session cookie, in seconds.

Default is 1209600 (2 weeks).
"""

SESSION_COOKIE_DOMAIN = smarter_settings.environment_platform_domain
"""
The domain to use for the session cookie.

This is set to the Smarter platform domain derived
from smarter_settings.

See:

- https://docs.djangoproject.com/en/6.0/ref/settings/#session-cookie-domain
- smarter_settings.environment_platform_domain
"""

SESSION_COOKIE_PATH = "/"
"""
The path to use for the session cookie.

Default is '/'. This is a placeholder.

See:

- https://docs.djangoproject.com/en/6.0/ref/settings/#session-cookie-path
"""

SESSION_COOKIE_HTTPONLY = True
"""
A boolean that determines whether the session cookie should be marked as "HttpOnly".

True, Django's default: the browser doesn't let JavaScript read the session cookie, so a
cross-site scripting bug can't steal a login. The web console doesn't read it.

See:

- https://docs.djangoproject.com/en/6.0/ref/settings/#session-cookie-httponly
"""

SECURE_PROXY_SSL_HEADER: tuple[str, str] | None = None
"""
A tuple representing a header/value combination that signifies a request is secure.

None here, for local development, where no proxy sits in front of Django. In AWS, Traefik
terminates TLS and forwards plain HTTP with ``X-Forwarded-Proto``, so ``smarter.settings.base_aws``
sets it to ``("HTTP_X_FORWARDED_PROTO", "https")``. Without it, ``request.is_secure()`` is always
False there, and ``build_absolute_uri()`` returns ``http://`` urls.

Set it only behind a proxy that overwrites the header: a client could otherwise send it, and make
Django treat a plain HTTP request as secure.

See: https://docs.djangoproject.com/en/6.0/ref/settings/#secure-proxy-ssl-header
"""

SILENCED_SYSTEM_CHECKS = [
    "security.W001",
    "security.W003",
    "security.W004",
    "security.W008",
]
"""
Django's system checks that Smarter silences.

``security.W001`` and ``security.W003`` say that ``django.middleware.security.SecurityMiddleware``
and ``django.middleware.csrf.CsrfViewMiddleware`` aren't in ``MIDDLEWARE``. Django looks for those
dotted paths, and Smarter installs subclasses of both instead. Django then skips the checks of the
settings that they read, e.g. ``SECURE_HSTS_SECONDS`` and ``CSRF_COOKIE_SECURE``, so
:func:`smarter.lib.django.checks.check_security_middleware_subclasses` runs them, and warns when a
subclass is missing.

``security.W004`` and ``security.W008`` say that ``SECURE_HSTS_SECONDS`` and ``SECURE_SSL_REDIRECT``
aren't set. In AWS, Traefik terminates TLS, redirects HTTP to HTTPS, and adds the
Strict-Transport-Security header (its ``https-redirect`` and ``hsts`` middlewares, in
smarter-infrastructure), in front of every host, including the deployed LLMClients and custom
domains, so Django doesn't do either again.
"""
