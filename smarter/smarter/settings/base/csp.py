"""
The Content Security Policy (CSP): from which sources a page of the platform may load scripts, styles and data.

The policy limits the damage of a cross-site scripting vulnerability, because the browser doesn't execute a script whose
source isn't listed. Django's ``ContentSecurityPolicyMiddleware`` sends it with every page.

The policy is in report-only mode: browsers report violations but block nothing. When a page needs a new external
source, add its origin to the directive for that type of content in :data:`SECURE_CSP_REPORT_ONLY`.
"""

import urllib.parse

from django.utils.csp import CSP

from smarter.common.conf import smarter_settings
from smarter.lib.django.csp import CSP_REPORT_PATH

from .storage import STATIC_URL

# -------------------------------
# Content Security Policy
# -------------------------------
CSP_STATIC_SOURCES: list[str] = []
"""The origin of ``STATIC_URL`` while the static files are on the CDN, else nothing: ``'self'`` covers ``/static/``."""

static_url_parts = urllib.parse.urlsplit(STATIC_URL)
if static_url_parts.netloc:
    static_origin = f"{static_url_parts.scheme}://{static_url_parts.netloc}"
    CSP_STATIC_SOURCES.append(static_origin)

csp_api_domain = smarter_settings.environment_api_domain
CSP_API_SOURCES: list[str] = [csp_api_domain, f"*.{csp_api_domain}"]
"""The environment's api host and its subdomains, which a deployed LLMClient's chat calls."""

CSP_GOOGLE_FONTS_STYLES = "https://fonts.googleapis.com"
"""The origin of the style sheets of Google Fonts."""

CSP_GOOGLE_FONTS_FILES = "https://fonts.gstatic.com"
"""The origin of the font files that the style sheets of Google Fonts load."""

CSP_GOOGLE_TAG_MANAGER = "https://www.googletagmanager.com"
"""The origin of Google Tag Manager's script."""

CSP_GOOGLE_ANALYTICS = "https://*.google-analytics.com"
"""The origins to which Google Analytics sends its data."""

CSP_JSDELIVR = "https://cdn.jsdelivr.net"
"""The CDN that the console's code editor (Monaco) loads from."""

CSP_REPORT_URL = urllib.parse.urljoin(smarter_settings.environment_url, CSP_REPORT_PATH)
"""
Where browsers send violation reports: :class:`smarter.lib.django.csp.CspReportView`.

It is on the platform's host, so that a page on a deployed LLMClient's host reports there too.
"""

SECURE_CSP_REPORT_ONLY = {
    "default-src": [CSP.SELF],
    "base-uri": [CSP.SELF],
    "object-src": [CSP.NONE],
    "form-action": [CSP.SELF],
    "script-src": [CSP.SELF, CSP.NONCE, *CSP_STATIC_SOURCES, CSP_JSDELIVR, CSP_GOOGLE_TAG_MANAGER],
    "style-src": [CSP.SELF, CSP.UNSAFE_INLINE, *CSP_STATIC_SOURCES, CSP_JSDELIVR, CSP_GOOGLE_FONTS_STYLES],
    "font-src": [CSP.SELF, "data:", *CSP_STATIC_SOURCES, CSP_JSDELIVR, CSP_GOOGLE_FONTS_FILES],
    "img-src": [CSP.SELF, "data:", "blob:", "https:"],
    "connect-src": [
        CSP.SELF,
        *CSP_STATIC_SOURCES,
        *CSP_API_SOURCES,
        CSP_JSDELIVR,
        CSP_GOOGLE_ANALYTICS,
        CSP_GOOGLE_TAG_MANAGER,
    ],
    "worker-src": [CSP.SELF, "blob:"],
    "report-uri": [CSP_REPORT_URL],
}
"""
The Content Security Policy that Django's ``ContentSecurityPolicyMiddleware`` sends, in report-only mode.

Browsers block nothing. They report what the policy would block to ``report-uri``, which logs each distinct
violation once an hour at WARNING (:mod:`smarter.lib.django.csp`). Inline scripts
in the Django templates carry ``nonce="{{ csp_nonce }}"``, and the console's page gets the same nonce
(:func:`smarter.apps.core.platform.console.app.with_csp_nonce`). Styles keep ``'unsafe-inline'``: React
and the Bootstrap theme set inline ``style`` attributes. A view that sets its own
``Content-Security-Policy`` header, such as the doodle artwork view, keeps it. Once the reports are clean,
the same dictionary moves to ``SECURE_CSP``, which enforces it.

See: https://docs.djangoproject.com/en/6.0/ref/csp/
"""
