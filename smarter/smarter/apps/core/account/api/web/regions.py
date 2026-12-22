"""
The states, provinces and other regions of a country, under the console's account api.

``GET /api/web/account/regions/?country=CA`` answers with them, for the Add New Account page's State or region field, which
suggests those of the country that the user chose. They are the subdivisions of ISO 3166-2, from ``pycountry``, which
also has the page's countries. The field may have any other text too, because the standard's list doesn't have every
region that people use in an address.

This endpoint is part of Smarter's Django-React integration. See
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

import re
from http import HTTPStatus

import pycountry
from django import http
from django.utils.translation import gettext as _

from smarter.apps.core.account.api.web.administered_accounts import may_add_users
from smarter.apps.core.account.api.web.contract import Region, Regions
from smarter.apps.core.account.api.web.views import errors_response
from smarter.apps.core.account.models import get_resolved_user
from smarter.lib.django.views import SmarterAuthenticatedNeverCachedWebView

NAME_NOTE = re.compile(r"\s*[\[*†].*$")
"""What follows some names in ``pycountry``: the name in another language, in brackets, or a footnote's mark."""


def country_regions(country: str) -> Regions:
    """
    Return the regions of a country.

    :param country: The country's ISO 3166 code, e.g. ``CA``.
    :returns: Its regions, by name. None for a country that has none, or a code that isn't a country's.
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
    """The regions that the Add New Account page suggests for a country."""

    http_method_names = ["get"]

    def get(self, request, *args, **kwargs) -> http.JsonResponse:
        """
        Return the regions of a country.

        :param request: The request, whose ``country`` is the country's ISO 3166 code.
        :returns: A :class:`~smarter.apps.core.account.api.web.contract.Regions`, as JSON, or 403 for a user who is neither
            staff nor a superuser.
        """
        if not may_add_users(get_resolved_user(request.user)):
            return errors_response(_("Only staff can add accounts."), status=HTTPStatus.FORBIDDEN)
        regions = country_regions(request.GET.get("country", ""))
        return http.JsonResponse(regions.to_json(), status=HTTPStatus.OK)


__all__ = ["RegionsView", "country_regions"]
