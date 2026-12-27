"""
The regions of a country: suggestions for the State or region field of the Add New Account page.

An account's address may be anywhere in the world, so the page can't have a fixed list of states. When the user
chooses a country, the page requests that country's regions, and suggests them as the user types.

For example, ``GET /api/web/account/regions/?country=CA`` returns Canada's provinces and territories, by name, each
with its code, such as ``BC`` for British Columbia. :func:`country_regions` reads them from the subdivisions of ISO
3166-2 in the ``pycountry`` package, which is also the source of the page's list of countries.

The regions are only suggestions. The field accepts any text, because the standard doesn't list every region that
people use in an address. Only staff and superusers, who may add accounts, may call the endpoint.

This endpoint is part of Smarter's Django-React integration. See
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

import re
from http import HTTPStatus

import pycountry
from django import http
from django.utils.translation import gettext as _

from smarter.apps.core.account.models import get_resolved_user
from smarter.apps.core.account.views.base import SmarterAuthenticatedNeverCachedWebView

from .administered_accounts import may_add_users
from .contract import Region, Regions
from .views import errors_response

NAME_NOTE = re.compile(r"\s*[\[*†].*$")
"""Matches what follows some names in ``pycountry``: a translation in brackets, or a footnote mark."""


def country_regions(country: str) -> Regions:
    """
    Return the regions of a country.

    A footnote mark, or a translation in brackets, is removed from a region's name. If two regions of a country have
    the same name, such as a province and its capital, the name is returned once.

    :param country: The country's ISO 3166 code, such as ``CA``.
    :returns: The regions, by name. Empty for a country that has none, and for an unknown code.
    """
    subdivisions = pycountry.subdivisions.get(country_code=country) or []
    codes: dict[str, str] = {}
    for subdivision in subdivisions:
        name = NAME_NOTE.sub("", subdivision.name)
        # e.g. BC, of CA-BC.
        code = subdivision.code.split("-", 1)[1]
        # a few names are those of two regions, e.g. a province and its capital, and are suggested once.
        codes.setdefault(name, code)
    regions = []
    for name in sorted(codes):
        regions.append(Region(code=codes[name], name=name))
    return Regions(regions=regions)


class RegionsView(SmarterAuthenticatedNeverCachedWebView):
    """
    Return the regions that the Add New Account page suggests for a country.

    Route: ``GET /api/web/account/regions/?country=<code>``. The page calls it when the user chooses a country. It
    needs a staff user or a superuser, as the page itself does, and answers ``403`` to anyone else. An unknown country
    isn't an error: the response is an empty list, and the user types the region.
    """

    http_method_names = ["get"]

    def get(self, request, *args, **kwargs) -> http.JsonResponse:
        """
        Return the regions of a country.

        :param request: The request, whose ``country`` query parameter is an ISO 3166 code.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: A :class:`~smarter.apps.core.account.api.web.contract.Regions`, as JSON; or ``403`` for a user who
            is neither staff nor a superuser.
        """
        if not may_add_users(get_resolved_user(request.user)):
            return errors_response(_("Only staff can add accounts."), status=HTTPStatus.FORBIDDEN)
        regions = country_regions(request.GET.get("country", ""))
        return http.JsonResponse(regions.to_json(), status=HTTPStatus.OK)


__all__ = ["RegionsView", "country_regions"]
