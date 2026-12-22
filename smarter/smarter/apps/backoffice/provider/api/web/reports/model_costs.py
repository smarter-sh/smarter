"""
The web console's Model costs api: the Reports page's Model costs reports.

- ``GET /api/web/provider/reports/model-costs/``: what each model of every Provider cost. Its query string is
  :class:`~smarter.apps.backoffice.provider.api.web.reports.usage_contract.ModelCostsQuery`: ``granularity`` (day, week, month or
  year), ``start`` and ``end`` (ISO dates). The answer is a
  :class:`~smarter.apps.backoffice.provider.api.web.reports.usage_contract.ModelCostsReport`.
- ``GET /api/web/provider/reports/model-costs/model/``: one model's usage. Its query string is
  :class:`~smarter.apps.backoffice.provider.api.web.reports.usage_contract.ModelCostDetailQuery`: the same, and ``provider`` (a
  Provider's id) and ``model`` (its name, which may have slashes). The answer is a
  :class:`~smarter.apps.backoffice.provider.api.web.reports.usage_contract.ModelCostDetailReport`.

Which calls a user sees is decided by :func:`~smarter.lib.reports.scope.usage_scope`: their own, their account's, or,
for a superuser, everyone's.
"""

from http import HTTPStatus

from django.http import HttpRequest, JsonResponse
from pydantic import ValidationError

from smarter.apps.backoffice.dashboard.api.web.reports.views import (
    bad_request,
    not_signed_in,
    query_fields,
)
from smarter.apps.backoffice.provider.api.web.reports.usage import readable_provider
from smarter.apps.backoffice.provider.api.web.reports.usage_contract import (
    ModelCostDetailQuery,
    ModelCostsQuery,
)
from smarter.apps.backoffice.provider.reports.model_costs import (
    build_model_costs,
    build_model_detail,
)
from smarter.lib import logging
from smarter.lib.django.views import SmarterAuthenticatedNeverCachedWebView
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.reports.periods import MAX_PERIODS, UsageQueryError

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROVIDER_LOGGING])

INVALID_RANGE = f"The range must end on or after its start, and have at most {MAX_PERIODS} periods."
"""The answer to a range that can't be reported, whichever rule it breaks.

The message is fixed, rather than the exception's own, so that nothing of an exception ever reaches the response.
"""


class ModelCostsView(SmarterAuthenticatedNeverCachedWebView):
    """What each model of every Provider cost over a range."""

    http_method_names = ["get"]

    def get(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Return the models' costs, as the signed-in user may see them.

        :param request: The request, whose query string is the report's query.
        :returns: The report, or 400 for an invalid query.
        """
        user_profile = self.user_profile
        if user_profile is None:
            return not_signed_in()
        try:
            query = ModelCostsQuery.model_validate(query_fields(request, ModelCostsQuery))
            report = build_model_costs(user_profile, query)
        except ValidationError as e:
            return bad_request(e)
        except UsageQueryError:
            logger.debug("model costs: a range that can't be reported")
            return JsonResponse({"error": INVALID_RANGE}, status=HTTPStatus.BAD_REQUEST)
        logger.debug("costs of %s models, %s, scope %s", len(report.models), query.granularity, report.scope)
        return JsonResponse(report.to_json(), status=HTTPStatus.OK)


class ModelCostDetailView(SmarterAuthenticatedNeverCachedWebView):
    """One model's usage over a range."""

    http_method_names = ["get"]

    def get(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Return a model's usage, as the signed-in user may see it.

        :param request: The request, whose query string is the report's query.
        :returns: The report, 400 for an invalid query, or 404 if the user may not read the Provider.
        """
        user_profile = self.user_profile
        if user_profile is None:
            return not_signed_in()
        try:
            query = ModelCostDetailQuery.model_validate(query_fields(request, ModelCostDetailQuery))
        except ValidationError as e:
            return bad_request(e)
        provider = readable_provider(user_profile, query.provider)
        if provider is None:
            return JsonResponse({"error": f"Provider {query.provider} not found."}, status=HTTPStatus.NOT_FOUND)
        try:
            report = build_model_detail(user_profile, provider, query)
        except UsageQueryError:
            logger.debug("model costs of Provider %s: a range that can't be reported", provider.pk)
            return JsonResponse({"error": INVALID_RANGE}, status=HTTPStatus.BAD_REQUEST)
        logger.debug("costs of a model of Provider %s, %s, scope %s", provider.pk, query.granularity, report.scope)
        return JsonResponse(report.to_json(), status=HTTPStatus.OK)


__all__ = ["INVALID_RANGE", "ModelCostDetailView", "ModelCostsView"]
