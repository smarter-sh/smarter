"""
The installed Django apps, the middleware and the template engine.

These settings determine which code runs, and in which order. The order of :data:`MIDDLEWARE` matters most: each request
passes through the list from top to bottom, and its response from bottom to top. Several entries depend on what an
earlier one has done, e.g. on the user that ``AuthenticationMiddleware`` has determined. The comments in the list
explain why each entry is where it is.

A new Smarter app must be added to :data:`INSTALLED_APPS`. In debug mode, except in unit tests, django-debug-toolbar is
added too.
"""

import sys

from smarter.common.conf import smarter_settings
from smarter.common.helpers.console_helpers import SmarterFormattedText
from smarter.lib import logging
from smarter.lib.typing import SmarterDictType

from .core import BASE_DIR

logger = logging.getSmarterLogger(__name__)


INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.admindocs",
    "django.contrib.humanize",
    "django_hosts",
    "storages",
    # smarter apps
    # -------------------------------
    "smarter.apps.core.annotation",
    "smarter.apps.core.drf",
    "smarter.apps.core.journal",
    "smarter.apps.core.platform",
    "smarter.apps.core.account",
    "smarter.apps.core.customdomain",
    "smarter.apps.core.docs",
    "smarter.apps.core.identity",
    "smarter.apps.core.infrastructure",
    "smarter.apps.core.manifest",
    "smarter.apps.core.secret",
    "smarter.apps.backoffice.api",
    "smarter.apps.backoffice.connection",
    "smarter.apps.backoffice.console",
    "smarter.apps.backoffice.guardrail",
    "smarter.apps.backoffice.harness",
    "smarter.apps.backoffice.llmhost",
    "smarter.apps.backoffice.llmtool",
    "smarter.apps.backoffice.mcpclient",
    "smarter.apps.backoffice.mcpserver",
    "smarter.apps.backoffice.orchestrator",
    "smarter.apps.backoffice.prompt",
    "smarter.apps.backoffice.provider",
    "smarter.apps.backoffice.proxy",
    "smarter.apps.backoffice.storage",
    "smarter.apps.backoffice.vectorsearch",
    "smarter.apps.backoffice.vectorstore",
    "smarter.apps.backoffice.visitor",
    "smarter.apps.frontoffice.appbuilder",
    "smarter.apps.frontoffice.catalog",
    "smarter.apps.frontoffice.doodle",
    "smarter.apps.frontoffice.interview",
    "smarter.apps.frontoffice.llmclient",
    "smarter.apps.frontoffice.platform_admin",
    # 3rd party apps
    # -------------------------------
    "rest_framework",
    "knox",
    "taggit",
    "corsheaders",
    "social_django",
    "waffle",
]
"""
The Django apps of the platform: Django's own, Smarter's, and those of third parties.

Smarter's apps are in three groups. ``core`` contains what all others depend on, ``backoffice`` contains the resources
behind an LLMClient, and ``frontoffice`` contains the applications that people use. If two apps provide a template, a
static file or a management command with the same name, Django uses that of the first app in the list.

See: https://docs.djangoproject.com/en/6.0/ref/settings/#installed-apps
"""

MIDDLEWARE = [
    # notes when the request started, for its journal entry's duration. It is first, so that the time
    # includes the rest of the middleware.
    # -------------------------------
    "smarter.apps.core.journal.middleware.SmarterRequestTimerMiddleware",
    #
    # this is a diagnostic middleware used for local development and testing.
    # It enforces the return type of all middleware in the request chain.
    # It should be placed at the beginning of the chain to catch any issues
    # as early as possible.
    # "smarter.lib.django.middleware.debug.MiddlewareDebugMiddleware",
    # -------------------------------
    #
    "django_hosts.middleware.HostsRequestMiddleware",
    #
    # routes a request for a Proxy's custom host, e.g. https://openai.llm.example.com/, to the Proxy's
    # passthrough: django-hosts gives a host that it doesn't know the console's urlconf. It is right
    # after django-hosts, which sets the urlconf, and before the security middleware, which accepts
    # the host because this middleware found its Proxy.
    # -------------------------------
    "smarter.apps.backoffice.proxy.middleware.SmarterProxyCustomHostMiddleware",
    #
    # replaces django.middleware.security.SecurityMiddleware: rejects, with a 400, a request for a
    # host that Smarter doesn't serve (smarter_settings.allowed_hosts, or a deployed llmclient's
    # domain), and sets Django's security headers. It is first, as Django recommends, so that a
    # request for a bad host, mostly bots, is rejected before the session, authentication and
    # profile middleware query the database. It doesn't need request.user.
    # -------------------------------
    "smarter.apps.frontoffice.llmclient.middleware.security.SmarterSecurityMiddleware",
    #
    # refuses, with a 403, a request from the internet for the platform or api host that didn't come
    # through CloudFront, when CloudFront and AWS WAF front them (platform_edge_origin_secrets, issue
    # #1301), so that the WAF can't be skipped by sending those hosts straight to the load balancer. It
    # is right after the host check, and before anything that queries the database or records the request.
    # -------------------------------
    "smarter.lib.django.middleware.edge_origin.SmarterEdgeOriginMiddleware",
    #
    # replaces corsheaders.middleware.CorsMiddleware. It handles cors, for the platform and for
    # deployed llmclients. It is near the top so that every response, including the errors that
    # later middleware returns, e.g. a 401 for an invalid api key or a 500, gets its CORS headers.
    # Otherwise the browser reports a CORS error in place of the real one. Its llmclient lookup
    # doesn't need request.user.
    # -------------------------------
    "smarter.lib.django.middleware.cors.SmarterCorsMiddleware",
    #
    # replaces whitenoise.middleware.WhiteNoiseMiddleware. It serves static files, compressed, and
    # answers them here, so that a static file request skips every middleware below it. It is after
    # SmarterCorsMiddleware, so that static files keep their CORS headers. Under ASGI, it streams
    # them, and every other FileResponse from below it, rather than have Django read each file whole.
    # -------------------------------
    "smarter.lib.django.middleware.static_files.SmarterWhiteNoiseMiddleware",
    #
    "django.contrib.sessions.middleware.SessionMiddleware",
    #
    #
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    #
    # replaces django.middleware.locale.LocaleMiddleware. It activates the
    # web console's language for each request, from the language cookie
    # (set by smarter.apps.core.account.session.language.set_language), or else, for a
    # signed-in user, the language they last chose, or else the browser's
    # Accept-Language header. It must come after AuthenticationMiddleware,
    # whose request.user it reads, and before CommonMiddleware.
    # -------------------------------
    "smarter.apps.core.account.middleware.console.SmarterLocaleMiddleware",
    #
    # replaces rest_framework.authentication.TokenAuthentication
    # for api-key token authentication. Adds waffle-switched enable,
    # and Django signals for logging context. This should be placed
    # near and after AuthenticationMiddleware
    # -------------------------------
    "smarter.apps.core.drf.middleware.SmarterTokenAuthenticationMiddleware",
    #
    # applies the UserProfile that a user with more than one chose in the
    # user menu, for the length of each request. It must come after
    # SessionMiddleware. See smarter.apps.core.account.session.profile_selection.
    # -------------------------------
    "smarter.apps.core.account.middleware.console.SmarterUserProfileSelectionMiddleware",
    #
    #
    "waffle.middleware.WaffleMiddleware",
    #
    # to manage logging context by user. This has to run AFTER
    # authentication middleware so that it can get the user info for logging context.
    # -------------------------------
    "smarter.lib.logging.middleware.SmarterRequestLogContextMiddleware",
    #
    # custom middleware that returns 400 responses for requests for common
    # sensitive files like .env, private key files, etc.
    # -------------------------------
    "smarter.lib.django.middleware.sensitive_files.SmarterBlockSensitiveFilesMiddleware",
    #
    # custom throttling middleware to block excessive 404 errors originating
    # from botnets probing for vulnerabilities.
    # -------------------------------
    "smarter.lib.django.middleware.excessive_404.SmarterBlockExcessive404Middleware",
    #
    # -------------------------------
    "django.middleware.common.CommonMiddleware",
    #
    #
    # this replaces django.middleware.csrf.SmarterCsrfViewMiddleware
    # to add llmclient-specific CSRF handling
    # -------------------------------
    "smarter.apps.core.account.middleware.csrf.SmarterCsrfViewMiddleware",
    #
    # -------------------------------
    # sends the Content-Security-Policy(-Report-Only) header from SECURE_CSP and
    # SECURE_CSP_REPORT_ONLY, and gives each request the nonce that templates
    # read as {{ csp_nonce }}.
    # -------------------------------
    "django.middleware.csp.ContentSecurityPolicyMiddleware",
    #
    # -------------------------------
    # to handle 'already associated error from python social auth'
    # -------------------------------
    "smarter.apps.core.account.auth.pipeline.SmarterSocialAuthExceptionMiddleware",
    #
    #
    ###########################################################################
    # Response middleware
    ###########################################################################
    #
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "django_hosts.middleware.HostsResponseMiddleware",
    "smarter.lib.django.middleware.json.SmarterJsonErrorMiddleware",
    "smarter.lib.django.middleware.html_minify.HTMLMinifyMiddleware",
]
"""
The middleware, in the order in which it processes a request.

Several entries replace a middleware of Django or of a third party with a subclass that adds behavior for Smarter, such
as the hosts of deployed LLMClients. Don't add the original as well. Middleware that rejects unwanted requests is near
the top, so that they are rejected before the database is queried.

See: https://docs.djangoproject.com/en/6.0/topics/http/middleware/
"""

if smarter_settings.debug_mode and "test" not in sys.argv:
    INSTALLED_APPS += [
        "debug_toolbar",
    ]
    logger.debug(
        SmarterFormattedText.text(
            "Debug mode is ON. debug_toolbar is added to INSTALLED_APPS.", SmarterFormattedText.BRIGHT_GREEN
        )
    )

    MIDDLEWARE += [
        "debug_toolbar.middleware.DebugToolbarMiddleware",
    ]
    logger.debug(
        SmarterFormattedText.text(
            "Debug mode is ON. debug_toolbar middleware is enabled.", SmarterFormattedText.BRIGHT_GREEN
        )
    )

TEMPLATES: list[SmarterDictType] = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [
            BASE_DIR / "templates",
        ],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.i18n",
                "django.template.context_processors.request",
                "django.template.context_processors.csp",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "smarter.apps.core.account.context_processors.base",
                "smarter.apps.core.platform.context_processors.branding",
                "smarter.apps.backoffice.console.context_processors.static_version",
                "smarter.apps.backoffice.console.context_processors.base",
                "smarter.apps.backoffice.console.context_processors.footer",
            ],
        },
    },
]
"""
The configuration of Django's template engine.

Templates are loaded from ``smarter/templates``, then from the ``templates`` folder of each app. The context processors
add variables to every template, e.g. the branding of the platform. The local environment also disables the caching of
templates.

See: https://docs.djangoproject.com/en/6.0/ref/settings/#templates
"""
