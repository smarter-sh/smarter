"""
Security settings: the CSRF and session cookies, the detection of HTTPS, and the silenced system checks.

The values here are suitable for local development over plain HTTP. :mod:`smarter.settings.base_aws` replaces those that
must be stricter when the platform is served over HTTPS, e.g. :data:`SESSION_COOKIE_SECURE`.

CSRF protection prevents another website from sending a request with the session of a signed-in user. Django sends a
token in a cookie, and requires it in a header or form field of every unsafe request, such as a ``POST``. A foreign
website can't read the cookie, and therefore can't send the header.
:class:`smarter.apps.core.account.middleware.csrf.SmarterCsrfViewMiddleware` extends Django's middleware for the hosts
of deployed LLMClients.
"""

from smarter.common.conf import smarter_settings

# -------------------------------
# Cross Site Request Forgery (CSRF) settings
# -------------------------------
CSRF_COOKIE_SECURE = False
"""
Whether the browser sends the CSRF cookie only over HTTPS.

It is False here, because local development uses ``http://localhost``, and True in :mod:`smarter.settings.base_aws`. It
works behind a proxy that terminates TLS, since the browser applies it to the url that it requested.

See: https://docs.djangoproject.com/en/6.0/ref/settings/#csrf-cookie-secure
"""

CSRF_COOKIE_NAME = "csrftoken"
"""
The name of the CSRF cookie, which is Django's default.

The session api sends the name to the web console, so that its JavaScript can find the cookie.

See: https://docs.djangoproject.com/en/6.0/ref/settings/#csrf-cookie-name
"""

CSRF_COOKIE_SAMESITE = "lax"
"""
Keep the browser from sending the CSRF cookie with cross-site requests, except when the user follows a link.

See: https://docs.djangoproject.com/en/6.0/ref/settings/#csrf-cookie-samesite
"""

CSRF_COOKIE_AGE = 60 * 60 * 24
"""
The lifetime of the CSRF cookie, in seconds (one day).

The session lasts longer (:data:`SESSION_COOKIE_AGE`). ``SmarterCsrfViewMiddleware`` therefore renews the cookie while
the user is active.

See: https://docs.djangoproject.com/en/6.0/ref/settings/#csrf-cookie-age
"""

CSRF_COOKIE_DOMAIN = smarter_settings.environment_platform_domain
"""
The domain of the CSRF cookie, which is that of the web console.

The browser also sends it to subdomains.

See: https://docs.djangoproject.com/en/6.0/ref/settings/#csrf-cookie-domain
"""

CSRF_COOKIE_PATH = "/"
"""
The path of the CSRF cookie, so that the browser sends it with requests for all pages.

See: https://docs.djangoproject.com/en/6.0/ref/settings/#csrf-cookie-path
"""

CSRF_COOKIE_HTTPONLY = False
"""
Let JavaScript read the CSRF cookie, because the web console sends its value in the ``X-CSRFToken`` header.

See: https://docs.djangoproject.com/en/6.0/ref/settings/#csrf-cookie-httponly
"""

CSRF_HEADER_NAME = "HTTP_X_CSRFTOKEN"
"""
The request header that contains the CSRF token, ``X-CSRFToken``, in the notation of Django's ``request.META``.

See: https://docs.djangoproject.com/en/6.0/ref/settings/#csrf-header-name
"""

CSRF_TRUSTED_ORIGINS = [
    smarter_settings.environment_platform_domain,
    smarter_settings.environment_api_domain,
]
"""
The other origins from which unsafe requests are accepted.

The values here have no effect. Django requires a scheme, e.g. ``https://``, which they don't have. The modules of all
environments replace them, e.g. :mod:`smarter.settings.base_aws`.

See: https://docs.djangoproject.com/en/6.0/ref/settings/#csrf-trusted-origins
"""

CSRF_USE_SESSIONS = False
"""
Store the CSRF token in a cookie instead of the session, because the web console reads it from the cookie.

See: https://docs.djangoproject.com/en/6.0/ref/settings/#csrf-use-sessions
"""

# -------------------------------
# Django session settings
# -------------------------------
SESSION_COOKIE_SAMESITE = "lax"
"""
Keep the browser from sending the session cookie with cross-site requests, except when the user follows a link.

The other values are ``Strict``, which excludes links too, ``None``, which always sends the cookie, and False, which
omits the attribute.

See: https://docs.djangoproject.com/en/6.0/ref/settings/#session-cookie-samesite
"""

SESSION_COOKIE_SECURE = False
"""
Whether the browser sends the session cookie only over HTTPS.

It is False here and True in :mod:`smarter.settings.base_aws`, for the same reasons as :data:`CSRF_COOKIE_SECURE`.

See: https://docs.djangoproject.com/en/6.0/ref/settings/#session-cookie-secure
"""

SESSION_COOKIE_NAME = "sessionid"
"""
The name of the session cookie, which is Django's default.

See: https://docs.djangoproject.com/en/6.0/ref/settings/#session-cookie-name
"""

SESSION_COOKIE_AGE = 1209600 * 2
"""
The lifetime of a user session, in seconds (28 days), after which the user must sign in again.

It is twice Django's default of two weeks.

See: https://docs.djangoproject.com/en/6.0/ref/settings/#session-cookie-age
"""

SESSION_COOKIE_DOMAIN = smarter_settings.environment_platform_domain
"""
The domain of the session cookie, which is that of the web console.

The browser also sends it to subdomains.

See: https://docs.djangoproject.com/en/6.0/ref/settings/#session-cookie-domain
"""

SESSION_COOKIE_PATH = "/"
"""
The path of the session cookie, so that the browser sends it with requests for all pages.

See: https://docs.djangoproject.com/en/6.0/ref/settings/#session-cookie-path
"""

SESSION_COOKIE_HTTPONLY = True
"""
Keep JavaScript from reading the session cookie, so that a cross-site scripting attack can't steal the session.

The web console doesn't need to read it.

See: https://docs.djangoproject.com/en/6.0/ref/settings/#session-cookie-httponly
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
