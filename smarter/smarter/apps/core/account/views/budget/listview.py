# pylint: disable=W0613
"""
The Budget list of the web console: its page, and the api from which the page gets the budgets.

A budget is a set of spending limits, such as $10 per month, that can be attached to any number of resources. The list
shows how much each of these resources has spent compared with its budget.

- :class:`BudgetListView` serves the page, ``/budget/``.
- :class:`BudgetListApiView` returns the budgets and their spending.
- :class:`BudgetListApiDeleteView` deletes a budget.

**Who sees what**

Superusers manage the budgets, so they see all of them. Any other user sees only the budgets that are attached to a
resource which they may see, and only those resources (:func:`visible_constraints`).
"""

from http import HTTPStatus
from typing import Optional

from django.core.handlers.asgi import ASGIRequest
from django.http import HttpRequest, JsonResponse

from smarter.apps.core.account.models import Budget, ResourceConstraint, UserProfile
from smarter.apps.core.account.models.budget import is_visible, resource_to_manifest
from smarter.apps.core.account.serializers import (
    BudgetSerializer,
    UserProfileSerializer,
)
from smarter.apps.core.account.views.base import SmarterAuthenticatedNeverCachedWebView
from smarter.apps.core.platform import services
from smarter.apps.core.platform.console.app import ConsoleAppView
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ACCOUNT_LOGGING])


def visible_constraints(user_profile: UserProfile, budget: Budget) -> list[ResourceConstraint]:
    """
    Return the attachments of a budget to the resources that a user may see.

    :param user_profile: The user's profile.
    :param budget: The budget.
    :returns: The budget's ResourceConstraints, ordered by resource locator. A superuser sees all of them.
    """
    constraints = budget.constraints.select_related("budget").order_by("resource_locator")  # type: ignore[attr-defined]
    if user_profile.user.is_superuser:
        return list(constraints)
    return [c for c in constraints if is_visible(user_profile, c.resource_locator)]


def budget_list_item(view: SmarterAuthenticatedNeverCachedWebView, budget: Budget, constraints) -> SmarterDictType:
    """
    Return a budget as the list displays it, with the spending of each of its resources.

    :param view: The view, which converts each resource's status to camelCase.
    :param budget: The budget.
    :param constraints: The ResourceConstraints of the budget to include.
    :returns: The serialized budget. Its ``resourceStatus`` contains each resource's status and manifest, and the url of
        the data for its spending chart.
    """
    resources = []
    for constraint in constraints:
        status = {
            key: float(value) if hasattr(value, "as_tuple") else value for key, value in constraint.status().items()
        }
        status["resource"] = resource_to_manifest(constraint.resource_locator)
        # the dashboard serves the series: see smarter.apps.core.platform.services.
        status["series_url"] = services.budget_series_url(constraint.resource_locator)
        resources.append(view.to_camel_case(status))
    retval = dict(BudgetSerializer(budget).data)
    retval["resourceStatus"] = resources
    return retval


class BudgetListView(ConsoleAppView):
    """
    Serves the Budget list page of the web console, at ``/budget/``.

    The response is the single-page console's ``index.html`` (ADR-035), which
    :class:`~smarter.apps.core.platform.console.app.ConsoleAppView` returns for every console path. The browser then
    renders the list, ``@smarter/budget-list``, and requests its content from :class:`BudgetListApiView`, which decides
    what the user may see.
    """


class BudgetListApiView(SmarterAuthenticatedNeverCachedWebView):
    """
    Returns the budgets that the user may see, with the spending of each resource to which they are attached.

    The Budget list page calls it with ``POST /api/web/account/budget/listview/``. Any signed-in user may call it. A
    superuser receives every budget. Any other user receives the budgets that are attached to a resource which they may
    see, with only those resources.
    """

    @property
    def formatted_class_name(self) -> str:
        """Return the class name and the instance id, formatted for log messages."""
        return f"{self.formatted_text(__name__)}.{BudgetListApiView.__name__}[{id(self)}]"

    def post(self, request: ASGIRequest, *args, **kwargs) -> JsonResponse:
        """
        Return the budgets that the user may see, with their resources.

        :param request: The request, which needs no body.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: JSON with ``user``, ``isSuperuser`` and the budgets as ``objects``, in order of name.
        """
        user_profile: UserProfile = self.user_profile  # type: ignore[assignment]
        objects = []
        for budget in Budget.objects.order_by("name"):
            constraints = visible_constraints(user_profile, budget)
            if constraints or user_profile.user.is_superuser:
                objects.append(budget_list_item(self, budget, constraints))
        retval = {
            "user": UserProfileSerializer(user_profile).data,
            "isSuperuser": user_profile.user.is_superuser,
            "objects": objects,
        }
        return JsonResponse(retval)


class BudgetListApiDeleteView(SmarterAuthenticatedNeverCachedWebView):
    """
    Deletes a budget, which removes its limits from every resource to which it is attached.

    The Budget list page calls it. Only a superuser may, because one budget can limit the resources of many accounts.
    Deleting the budget also deletes the locks that it caused, so a resource that had exceeded it can be used again
    immediately.
    """

    @property
    def formatted_class_name(self) -> str:
        """Return the class name and the instance id, formatted for log messages."""
        return f"{self.formatted_text(__name__)}.{BudgetListApiDeleteView.__name__}[{id(self)}]"

    def post(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Delete a budget.

        :param request: The request.
        :param args: Unused.
        :param kwargs: ``budget_id``, the budget's id.
        :returns: A JSON response: 200, or 403 if the user isn't a superuser, or 404 if the budget doesn't exist.
        """
        budget_id = kwargs.get("budget_id")
        if not self.user_profile or not self.user_profile.user.is_superuser:
            return JsonResponse({"error": "Only superusers may delete a budget."}, status=HTTPStatus.FORBIDDEN)
        budget: Optional[Budget] = None
        if budget_id is not None:
            budget = Budget.objects.filter(id=budget_id).first()
        if budget is None:
            return JsonResponse({"error": f"Budget with id {budget_id} not found."}, status=HTTPStatus.NOT_FOUND)
        budget.delete()
        logger.info("deleted budget %s.", budget)
        return JsonResponse({"message": f"Budget with id {budget_id} deleted successfully."}, status=HTTPStatus.OK)
