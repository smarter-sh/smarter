"""
The endpoint that receives Content Security Policy violation reports from browsers.

Django's ``ContentSecurityPolicyMiddleware`` sends the policy (``SECURE_CSP_REPORT_ONLY``), whose ``report-uri``
directive is :data:`CSP_REPORT_PATH` on the platform's host. Browsers send reports in one of two formats, both of which
:class:`CspViolation` supports:

- ``application/csp-report``: a ``{"csp-report": {...}}`` object with kebab-case keys.
- ``application/reports+json``: a list of Reporting API reports, each with a ``body`` that has camelCase keys.

:class:`CspReportView` logs each distinct violation at WARNING level, at most once per hour, so that a policy can be
evaluated before it is enforced. The endpoint is public. It therefore limits the size of the request body
(:data:`MAX_REPORT_BYTES`) and the number of reports per request (:data:`MAX_REPORTS_PER_REQUEST`).

A report can contain secrets and personal data, such as the token in a password reset link, a signed URL, or text that a
user entered. The log therefore identifies the page by the name of its URL pattern, the blocked resource by its origin,
and the script by its path. The code sample, the referrer, the policy and the client's address are never logged.
"""

import hashlib
from typing import Optional
from urllib.parse import urlsplit

from cache_results import lazy_cache
from django.conf import settings
from django.http import HttpRequest, HttpResponse
from django.urls import Resolver404, resolve
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.csrf import csrf_exempt
from pydantic import AliasChoices, BaseModel, ConfigDict, Field, ValidationError

from smarter.lib import json, logging
from smarter.lib.cache.exceptions import CACHE_EXCEPTIONS

logger = logging.getSmarterLogger(__name__)

CSP_REPORT_PATH = "/csp-report/"
"""The path of the endpoint, to which the policy's ``report-uri`` directive refers."""

MAX_REPORT_BYTES = 64 * 1024
"""
The maximum size of a request body, in bytes.

A typical report is a few kilobytes.
"""

MAX_REPORTS_PER_REQUEST = 20
"""The maximum number of reports that are processed from an ``application/reports+json`` request."""

DEDUPLICATION_SECONDS = 60 * 60
"""The period in which a repeated violation isn't logged again, in seconds."""

CACHE_KEY_PREFIX = "smarter.lib.django.csp.violation."
"""The prefix of the cache keys that record the violations that have been logged, which is followed by a digest."""

MAX_VALUE_LENGTH = 200
"""The maximum length of a value in the log, in characters."""


class CspViolation(BaseModel):
    """
    A Content Security Policy violation, in either report format.

    Other fields are ignored because they can contain sensitive data: ``script-sample`` and ``sample`` contain text from
    the page, ``referrer`` a URL, and ``original-policy`` the entire policy.
    """

    model_config = ConfigDict(extra="ignore")

    document_uri: str = Field("", validation_alias=AliasChoices("document-uri", "documentURL"))
    blocked_uri: str = Field("", validation_alias=AliasChoices("blocked-uri", "blockedURL"))
    effective_directive: str = Field(
        "", validation_alias=AliasChoices("effective-directive", "effectiveDirective", "violated-directive")
    )
    source_file: str = Field("", validation_alias=AliasChoices("source-file", "sourceFile"))
    line_number: Optional[int] = Field(None, validation_alias=AliasChoices("line-number", "lineNumber"))
    disposition: str = ""


def truncated(value: str) -> str:
    """
    Truncate a value to :data:`MAX_VALUE_LENGTH` characters.

    :param value: The value to log.
    :returns: The value. If it was truncated, it ends with ``...``.
    """
    if len(value) <= MAX_VALUE_LENGTH:
        return value
    start = value[:MAX_VALUE_LENGTH]
    return f"{start}..."


def blocked_origin(blocked_uri: str) -> str:
    """
    Return the origin of a blocked resource, without its path or query string.

    :param blocked_uri: The blocked URI of the report: a URL, or a keyword such as ``inline`` or ``eval``.
    :returns: The origin as ``scheme://host``, only the scheme for a URL without a host (``data``, ``blob``), or the
        keyword.
    """
    parts = urlsplit(blocked_uri)
    if parts.netloc:
        origin = f"{parts.scheme}://{parts.netloc}"
        return truncated(origin)
    if parts.scheme:
        return parts.scheme
    return truncated(blocked_uri)


def source_path(source_file: str) -> str:
    """
    Return the URL of the script that caused a violation, without its query string and fragment.

    :param source_file: The source file of the report, a URL.
    :returns: The URL as ``scheme://host/path``, or an empty string if it has no host.
    """
    parts = urlsplit(source_file)
    if not parts.netloc:
        return ""
    path = f"{parts.scheme}://{parts.netloc}{parts.path}"
    return truncated(path)


def document_name(document_uri: str) -> str:
    """
    Return the host of a page and the name of its URL pattern.

    The path isn't included because it can contain a secret, such as the token in a password reset link.

    :param document_uri: The document URI of the report.
    :returns: The host and the name, e.g. ``platform.example.com login_view``, or only the host if the path doesn't
        match a URL pattern of the platform.
    """
    parts = urlsplit(document_uri)
    host = truncated(parts.netloc)
    try:
        match = resolve(parts.path or "/", urlconf=settings.ROOT_URLCONF)
    except Resolver404:
        return host
    return f"{host} {match.view_name}"


def raw_violations_in(data: object) -> list[object]:
    """
    Extract the unvalidated violations from the parsed body of a report request.

    :param data: The parsed body: a ``{"csp-report": {...}}`` object or a list of Reporting API reports.
    :returns: The ``csp-report`` object, or the ``body`` of each ``csp-violation`` report among the first
        :data:`MAX_REPORTS_PER_REQUEST` reports. The list is empty if the body has any other format.
    """
    retval: list[object] = []
    if isinstance(data, dict):
        retval.append(data.get("csp-report"))
        return retval
    if not isinstance(data, list):
        return retval
    for report in data[:MAX_REPORTS_PER_REQUEST]:
        if not isinstance(report, dict):
            continue
        if report.get("type") != "csp-violation":
            continue
        retval.append(report.get("body"))
    return retval


def violations_in(body: bytes) -> list[CspViolation]:
    """
    Parse the violations in the body of a report request, in either format.

    :param body: The request body.
    :returns: The valid violations, at most :data:`MAX_REPORTS_PER_REQUEST`. The list is empty if the body isn't a
        report.
    """
    try:
        data = json.loads(body)
    except ValueError:
        return []

    raw_violations = raw_violations_in(data)
    retval = []
    for raw in raw_violations:
        if not isinstance(raw, dict):
            continue
        try:
            violation = CspViolation.model_validate(raw)
        except ValidationError:
            continue
        retval.append(violation)
    return retval


def log_violation(violation: CspViolation) -> bool:
    """
    Log a violation at WARNING level, unless it was already logged in the last :data:`DEDUPLICATION_SECONDS` seconds.

    :param violation: The violation.
    :returns: True if the violation was logged.
    """
    directive = truncated(violation.effective_directive)
    blocked = blocked_origin(violation.blocked_uri)
    page = document_name(violation.document_uri)
    source = source_path(violation.source_file)
    line_number = violation.line_number

    identity = "|".join([directive, blocked, page, source, str(line_number)])
    digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()
    cache_key = f"{CACHE_KEY_PREFIX}{digest}"
    try:
        is_new = lazy_cache.add(cache_key, True, timeout=DEDUPLICATION_SECONDS)
    except CACHE_EXCEPTIONS as e:
        # one line, no traceback: Redis being away is an outage to report, not a bug to debug.
        # The violation is logged, undeduplicated, until Redis is back (issue #1091).
        logger.warning("the cache failed, logging the violation without deduplicating it: %s", e)
        is_new = True
    if not is_new:
        return False

    location = source or "the page"
    # a violation without a line number, e.g. a manifest's, is reported without one.
    if line_number is not None:
        location = f"{location} line {line_number}"
    logger.warning(
        "Content Security Policy (%s) violation: %s blocked %s on %s, from %s.",
        truncated(violation.disposition) or "unknown",
        directive,
        blocked,
        page,
        location,
    )
    return True


@method_decorator(csrf_exempt, name="dispatch")
class CspReportView(View):
    """
    A public view that logs the Content Security Policy violations that browsers report.

    It responds with ``204`` whether or not the body is a valid report.
    """

    http_method_names = ["post"]

    def post(self, request: HttpRequest, *args, **kwargs) -> HttpResponse:
        """
        Log the violations in the request body.

        :param request: The HTTP request.
        :returns: ``204``; ``400`` if the ``Content-Length`` header isn't a number; or ``413`` if the body is larger
            than :data:`MAX_REPORT_BYTES`.
        """
        content_length = request.META.get("CONTENT_LENGTH") or "0"
        if not content_length.isdigit():
            return HttpResponse(status=400)
        if int(content_length) > MAX_REPORT_BYTES:
            return HttpResponse(status=413)
        violations = violations_in(request.body)
        for violation in violations:
            log_violation(violation)
        return HttpResponse(status=204)
