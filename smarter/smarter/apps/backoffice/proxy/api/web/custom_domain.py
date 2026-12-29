# pylint: disable=W0613
"""
Set a Proxy's custom domain from the web console: the Custom domain of a Proxy's Details.

``POST /api/web/proxy/custom-domain/<proxy id>/``, with ``{"customDomain": "<name>"}`` to serve the Proxy on a
CustomDomain of the user's account too, at ``<name of the Proxy>.<domain>``, or ``{"customDomain": null}`` to stop. It
applies the same rules as a manifest's ``spec.customDomain`` (see :mod:`smarter.apps.backoffice.proxy.custom_domains`),
and only the Proxy's owner may change it. Saving the Proxy serves it on its new custom host, once the domain is
verified, and stops serving it on the old one: see :mod:`smarter.apps.backoffice.proxy.receivers`.

The response is the Proxy, as the Proxy list api serializes it, so that the page shows its new URL.

``GET`` on the same url lists the CustomDomains that the Proxy may have, the account's, and whether the user may change
it, so that the page offers a choice, or says to clone a Proxy that isn't theirs.
"""

from http import HTTPStatus
from typing import Optional

from django.db import transaction
from django.http import HttpRequest, JsonResponse
from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel

from smarter.apps.backoffice.proxy.caching import (
    invalidate_all_cached_proxies_for_user_profile,
)
from smarter.apps.backoffice.proxy.custom_domains import (
    ProxyCustomDomainError,
    ProxyCustomDomainNotFoundError,
    available_custom_domains,
    check_custom_host_is_free,
    resolve_custom_domain,
)
from smarter.apps.backoffice.proxy.models import Proxy
from smarter.apps.backoffice.proxy.serializers import ProxySerializer
from smarter.apps.core.account.models import UserProfile
from smarter.apps.core.account.views.base import SmarterAuthenticatedNeverCachedWebView
from smarter.apps.core.customdomain.models import CustomDomain
from smarter.lib import json, logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROXY_LOGGING])

CUSTOM_DOMAIN_KEY = "customDomain"
"""The request body's field: the CustomDomain's name, or null for none."""


def requested_custom_domain(body: bytes) -> tuple[Optional[str], str]:
    """
    Return the name of the CustomDomain in a request's body.

    :param body: The request body, e.g. ``{"customDomain": "llm_example_com"}``.
    :returns: The name, or None to remove the custom domain; and an error message for an invalid body, else "".
    """
    try:
        data = json.loads(body or b"{}")
    except ValueError:
        return None, "The body is not JSON."
    if not isinstance(data, dict) or CUSTOM_DOMAIN_KEY not in data:
        return None, f"The body has no {CUSTOM_DOMAIN_KEY}."
    name = data[CUSTOM_DOMAIN_KEY]
    if name is None:
        return None, ""
    if not isinstance(name, str):
        return None, f"{CUSTOM_DOMAIN_KEY} is a CustomDomain's name, or null."
    return name.strip() or None, ""


class CustomDomainChoice(BaseModel):
    """A CustomDomain that a Proxy may have."""

    model_config = ConfigDict(alias_generator=to_camel, validate_by_name=True, serialize_by_alias=True)

    id: int
    name: str
    domain_name: str
    verified: bool

    @classmethod
    def of(cls, custom_domain: CustomDomain) -> "CustomDomainChoice":
        """
        Return a CustomDomain, as the api describes it.

        :param custom_domain: The CustomDomain.
        :returns: The choice.
        """
        return cls(
            id=custom_domain.pk,
            name=custom_domain.name,
            domain_name=custom_domain.domain_name,
            verified=custom_domain.is_verified,
        )


class CustomDomainChoices(BaseModel):
    """The answer of ``GET``: the CustomDomains that a Proxy may have, and whether the user may change it."""

    model_config = ConfigDict(alias_generator=to_camel, validate_by_name=True, serialize_by_alias=True)

    can_change: bool
    custom_domains: list[CustomDomainChoice]


class ProxyCustomDomainView(SmarterAuthenticatedNeverCachedWebView):
    """List the CustomDomains that a Proxy may have; and set or remove its custom domain, for its owner."""

    def get(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        List the account's CustomDomains, and whether the user owns the Proxy, and so may change its domain.

        :param request: The request.
        :param kwargs: The url's ``proxy_id``.
        :returns: :class:`CustomDomainChoices`, as JSON.
        """
        user_profile: UserProfile = self.user_profile  # type: ignore[assignment]
        proxy_id: int = kwargs["proxy_id"]
        owned = Proxy.objects.with_ownership_permission_for(user_profile.user)  # type: ignore[attr-defined]
        can_change = owned.filter(pk=proxy_id).exists()
        choices = []
        for custom_domain in available_custom_domains(user_profile):
            choices.append(CustomDomainChoice.of(custom_domain))
        answer = CustomDomainChoices(can_change=can_change, custom_domains=choices)
        return JsonResponse(answer.model_dump(mode="json"), status=HTTPStatus.OK)

    def post(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Set the Proxy's custom domain to the body's ``customDomain``, or remove it for null.

        :param request: The request.
        :param kwargs: The url's ``proxy_id``.
        :returns: The Proxy, serialized; 400 for an invalid body or a host that another resource has, 404 for a
            Proxy that the user doesn't own, or a CustomDomain that isn't in their account.
        """
        user_profile: UserProfile = self.user_profile  # type: ignore[assignment]
        proxy_id: int = kwargs["proxy_id"]
        name, body_error = requested_custom_domain(request.body)
        if body_error:
            return JsonResponse({"error": body_error}, status=HTTPStatus.BAD_REQUEST)
        owned = Proxy.objects.with_ownership_permission_for(user_profile.user)  # type: ignore[attr-defined]
        proxy = owned.filter(pk=proxy_id).first()
        if proxy is None:
            logger.warning("Proxy %s not found, or not owned by user %s.", proxy_id, user_profile.user.pk)
            return JsonResponse(
                {"error": f"Proxy {proxy_id} not found, or not yours. Clone a built-in Proxy to give it a domain."},
                status=HTTPStatus.NOT_FOUND,
            )
        try:
            with transaction.atomic():
                proxy.custom_domain = resolve_custom_domain(name, user_profile)
                check_custom_host_is_free(proxy)
                proxy.save()
        except ProxyCustomDomainNotFoundError as e:
            return JsonResponse({"error": str(e)}, status=HTTPStatus.NOT_FOUND)
        except ProxyCustomDomainError as e:
            return JsonResponse({"error": str(e)}, status=HTTPStatus.BAD_REQUEST)
        invalidate_all_cached_proxies_for_user_profile(user_profile=user_profile)
        logger.info("user %s set the custom domain of Proxy %s to %s", user_profile.user.pk, proxy.pk, name or "none")
        data = ProxySerializer(proxy, context={"request": request}).data
        return JsonResponse(data, status=HTTPStatus.OK)  # type: ignore[arg-type]


__all__ = [
    "CUSTOM_DOMAIN_KEY",
    "CustomDomainChoice",
    "CustomDomainChoices",
    "ProxyCustomDomainView",
    "requested_custom_domain",
]
