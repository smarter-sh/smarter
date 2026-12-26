"""
The REST api's token usage endpoint, ``GET /api/v1/accounts/usage/``: the tokens that the caller's LLM requests used.

With this endpoint, a client can read programmatically what the web console charts on its dashboard. Both get their
figures from :mod:`smarter.apps.core.account.billing.token_usage`, so the two always agree.

For example, ``GET /api/v1/accounts/usage/?periodicity=7_days`` returns seven points, one per day, oldest first. Each
has the number of charges, the tokens of the prompts and of the completions, and the cost in US dollars. Any
authenticated user may call the endpoint, and it reports only on that user.
"""

from http import HTTPStatus

from rest_framework.request import Request
from rest_framework.response import Response

from smarter.apps.core.account.api.token_authentication_helpers import (
    SmarterAuthenticatedAPIView,
)
from smarter.apps.core.account.billing.token_usage import (
    TokenUsageWindow,
    token_usage_series,
)
from smarter.apps.core.account.models import UserProfile, get_resolved_user
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ACCOUNT_LOGGING])


class TokenUsageView(SmarterAuthenticatedAPIView):
    """
    Return the tokens that the caller's LLM requests used, over a window of time that ends now.

    The query parameter ``periodicity`` names the window: ``12_hours``, ``24_hours`` (the default), ``7_days``,
    ``1_month`` or ``1_year``. See :class:`~smarter.apps.core.account.billing.token_usage.TokenUsageWindow`. The
    response is a :class:`~smarter.apps.core.account.billing.token_usage.TokenUsageSeries` of the charges to the
    caller's user profile. It is cached, so the newest point may be five minutes old. The response to an unknown
    ``periodicity`` is ``400``.
    """

    def get(self, request: Request, *args, **kwargs) -> Response:
        """
        Return the caller's token usage over the window that the query names.

        :param request: The request, whose ``periodicity`` query parameter names the window.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: The window's points, or ``400`` with the valid values if the ``periodicity`` is unknown.
        """
        periodicity = request.query_params.get("periodicity") or TokenUsageWindow.DEFAULT
        try:
            TokenUsageWindow.get(periodicity)
        except ValueError as e:
            return Response({"detail": str(e)}, status=HTTPStatus.BAD_REQUEST)
        user = get_resolved_user(request.user)
        user_profile = UserProfile.get_cached_object(user=user)  # type: ignore[arg-type]
        logger.debug("periodicity=%s", periodicity)
        series = token_usage_series(user_profile.record_locator, periodicity)  # type: ignore[union-attr]
        return Response(series, status=HTTPStatus.OK)


__all__ = ["TokenUsageView"]
