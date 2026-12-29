"""
The CORS origins that an LLMClient's manifest allows.

A web page that embeds Smarter Chat (the ``@smarter.sh/ui-chat`` npm package) calls the LLMClient's APIs from the
browser, across origins, with credentials. The platform's CORS settings (``CORS_ALLOWED_ORIGINS`` and
``CORS_ALLOWED_ORIGIN_REGEXES``) allow the platform's own origins. An LLMClient's manifest can allow others, in
``spec.config.prompt.allowedOrigins``.

:func:`allow_llmclient_origins` applies them. It is a receiver of ``django-cors-headers``' ``check_request_enabled``
signal, and allows the origin of a request, or of its preflight request, by returning True.

It considers only requests to these paths:

- On a deployed LLMClient's own host: :data:`~smarter.apps.frontoffice.llmclient.models.utils.LLMCLIENT_HOST_PATHS`,
  e.g. ``/config/`` and ``/prompt/``.
- On the platform's API: ``/api/v1/llm-clients/<hashed_id or id>/``, followed by ``config/``, ``prompt/``,
  ``feedback/``, ``transcription/``, ``attachments/`` or ``prompt/config/``.
"""

import re
from typing import Optional

from corsheaders.signals import check_request_enabled
from django.dispatch import receiver
from django.http import HttpRequest

from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .models import LLMClient, get_cached_llmclient_by_request
from .models.utils import LLMCLIENT_HOST_PATHS

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.LLM_CLIENT_LOGGING, SmarterWaffleSwitches.MIDDLEWARE_LOGGING]
)

API_PATH_PATTERN = re.compile(
    r"^/api/v1/llm-clients/(?P<identifier>[\w-]+)/"
    r"(?:config/|prompt/|feedback/|transcription/|attachments/|prompt/config/)$"
)
"""The paths of the APIs that Smarter Chat calls, on the platform's API."""


def _host(request: HttpRequest) -> str:
    """
    Return the request's host in lower case, without its port.

    :param request: The request.
    :returns: The host, or an empty string if Django doesn't allow it.
    """
    try:
        return request.get_host().split(":")[0].lower()
    # pylint: disable=broad-exception-caught
    except Exception:
        return ""


def _platform_hosts() -> set[str]:
    """
    Return the platform's own hosts, which never belong to a deployed LLMClient.

    :returns: The hosts of the web console and the API in this environment, in lower case, without their ports.
    """
    return {
        str(host).split(":")[0].lower()
        for host in (smarter_settings.environment_platform_domain, smarter_settings.environment_api_domain)
        if host
    }


def llmclient_for_cors(request: HttpRequest) -> Optional[LLMClient]:
    """
    Return the LLMClient whose API a request calls.

    :param request: The request, which may be a CORS preflight request.
    :returns: The LLMClient, or None if the request's path isn't that of one of its APIs, or the LLMClient can't
        be found.
    """
    match = API_PATH_PATTERN.match(request.path)
    if match:
        identifier = match.group("identifier")
        try:
            llmclient_id = int(identifier) if identifier.isdigit() else LLMClient.id_from_hashed_id(identifier)
            return LLMClient.get_cached_object(pk=llmclient_id)
        # pylint: disable=broad-exception-caught
        except Exception:
            return None
    if request.path in LLMCLIENT_HOST_PATHS and _host(request) not in _platform_hosts():
        try:
            return get_cached_llmclient_by_request(request)
        # pylint: disable=broad-exception-caught
        except Exception:
            return None
    return None


def origin_allowed(origin: Optional[str], llmclient: Optional[LLMClient]) -> bool:
    """
    Return whether an LLMClient allows an origin.

    :param origin: The request's ``Origin`` header. Its case and a trailing slash are ignored.
    :param llmclient: The LLMClient.
    :returns: True if the origin is in the LLMClient's ``allowed_origins``. False if either argument is None.
    """
    if not origin or not llmclient:
        return False
    allowed = llmclient.allowed_origins or []
    return origin.strip().lower().rstrip("/") in allowed


@receiver(check_request_enabled, dispatch_uid="smarter.apps.frontoffice.llmclient.cors.allow_llmclient_origins")
def allow_llmclient_origins(sender, request: HttpRequest, **kwargs) -> bool:
    """
    Allow a cross-origin request if the LLMClient that it calls allows its origin.

    ``django-cors-headers`` sends the signal for a request whose origin the platform's CORS settings don't allow. A
    request that can't be resolved to an LLMClient isn't allowed, and raises no exception.

    :param sender: The signal's sender, which is unused.
    :param request: The request.
    :param kwargs: The signal's other arguments, which are unused.
    :returns: True to allow the request's origin.
    """
    origin = request.headers.get("Origin")
    if not origin:
        return False
    llmclient = llmclient_for_cors(request)
    allowed = origin_allowed(origin, llmclient)
    if allowed:
        logger.debug(
            "allowed origin %s for llmclient %s",
            origin,
            llmclient,
        )
    return allowed


__all__ = ["allow_llmclient_origins", "llmclient_for_cors", "origin_allowed"]
