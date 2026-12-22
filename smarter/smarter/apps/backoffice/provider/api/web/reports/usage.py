"""
The web console's Provider usage api: the reports of a Provider's Reports tab.

- ``GET /api/web/provider/reports/usage/<provider id>/``: the Provider's usage report, as the signed-in user may see it. Its
  query string is :class:`~smarter.apps.backoffice.provider.api.web.reports.usage_contract.ProviderUsageQuery`: ``granularity``
  (day, week, month or year), ``start`` and ``end`` (ISO dates), ``user`` (a profile id) and ``apiKey`` (a key id, or
  ``none``). The answer is a :class:`~smarter.apps.backoffice.provider.api.web.reports.usage_contract.ProviderUsageReport`.

The user must be able to read the Provider. Which of its calls they see is decided by
:func:`~smarter.lib.reports.scope.usage_scope`: their own, their account's, or, for a superuser, everyone's, with the
provider's own billing beside them.
"""

from http import HTTPStatus
from typing import Optional

from django.http import HttpRequest, JsonResponse
from pydantic import ValidationError

from smarter.apps.backoffice.provider.api.web.reports.usage_contract import (
    ProviderUsageQuery,
)
from smarter.apps.backoffice.provider.models import Provider
from smarter.apps.backoffice.provider.reports.usage import build_report
from smarter.apps.core.account.models import UserProfile
from smarter.lib import logging
from smarter.lib.django.views import SmarterAuthenticatedNeverCachedWebView
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.reports.periods import UsageQueryError
from smarter.lib.typing import SmarterDictType

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROVIDER_LOGGING])

QUERY_FIELDS = ("granularity", "start", "end", "user", "apiKey")
"""The query string's fields.

Any other is ignored.
"""


def query_of(request: HttpRequest) -> ProviderUsageQuery:
    """
    The report that a request asks for.

    :param request: The request.
    :returns: Its query, validated.
    :raises ValidationError: if a field is invalid, e.g. an unknown granularity or a malformed date.
    """
    fields: SmarterDictType = {}
    for name in QUERY_FIELDS:
        value = request.GET.get(name)
        if value:
            fields[name] = value
    return ProviderUsageQuery.model_validate(fields)


def readable_provider(user_profile: UserProfile, provider_id: int) -> Optional[Provider]:
    """
    A Provider that a user may read, for its reports: any Provider for a superuser, else one they may read.

    :param user_profile: The user's profile.
    :param provider_id: The Provider's id.
    :returns: The Provider, or None if there is none that they may read.
    """
    user = user_profile.user
    if user.is_superuser:
        providers = Provider.objects.all()
    else:
        providers = Provider.objects.with_read_permission_for(user)  # type: ignore[attr-defined]
    retval = providers.filter(pk=provider_id).first()
    return retval


class ProviderUsageView(SmarterAuthenticatedNeverCachedWebView):
    """A Provider's usage report."""

    def get(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Return a Provider's usage report.

        :param request: The request, whose query string is the report's query.
        :param kwargs: ``provider_id``, the Provider's id.
        :returns: The report, 400 for an invalid query, or 404 if the user may not read the Provider.
        """
        user_profile = self.user_profile
        if user_profile is None:
            return JsonResponse({"error": "Not signed in."}, status=HTTPStatus.UNAUTHORIZED)
        provider_id: int = kwargs["provider_id"]
        provider = readable_provider(user_profile, provider_id)
        if provider is None:
            return JsonResponse({"error": f"Provider {provider_id} not found."}, status=HTTPStatus.NOT_FOUND)
        try:
            query = query_of(request)
            report = build_report(provider, user_profile, query)
        except ValidationError as e:
            messages = [error["msg"] for error in e.errors()]
            return JsonResponse({"error": "; ".join(messages)}, status=HTTPStatus.BAD_REQUEST)
        except UsageQueryError as e:
            return JsonResponse({"error": str(e)}, status=HTTPStatus.BAD_REQUEST)
        logger.debug("usage of Provider %s, %s, scope %s", provider.name, query.granularity, report.scope)
        return JsonResponse(report.to_json(), status=HTTPStatus.OK)


__all__ = ["ProviderUsageView", "query_of", "readable_provider"]
