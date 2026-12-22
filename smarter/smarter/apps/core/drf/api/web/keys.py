# pylint: disable=W0613
"""
The web console's API key manager: list, issue, revoke, delete and budget Smarter API keys.

Mounted at ``/api/web/authtoken/keys/``. A Proxy's API Keys tab calls it with ``?scope=`` set to
the Proxy's record locator, to manage the keys that may call only that Proxy. Every response is a
model of :mod:`smarter.apps.core.drf.api.web.contract`.

- ``GET keys/?scope=<locator>``: the keys that the user may read, with their usage over the last
  :data:`USAGE_DAYS` days and their budgets, and the budgets that the user may attach. ``?key=<key_id>``
  narrows it to one key, e.g. for the API Keys list's detail of a key.
- ``POST keys/``: issue a key, :class:`~smarter.apps.core.drf.api.web.contract.ApiKeyCreateRequest`. The
  response has its secret token, which is never shown again.
- ``PATCH keys/<key_id>/``: revoke a key, or activate it again.
- ``DELETE keys/<key_id>/``: delete a key.
- ``POST|DELETE keys/<key_id>/budgets/<budget_id>/``: attach a budget to a key, or detach it.

Any key can have budgets: a request that a key authenticates is charged to the key's record
locator, and refused while a budget's lock forbids charges to it. Only an account's administrators
issue keys, as for every Smarter API key, and a scoped key only for a resource that they may see.
"""

import uuid
from datetime import date, datetime, time, timedelta
from datetime import timezone as dt_timezone
from decimal import Decimal
from http import HTTPStatus
from typing import Optional

from django.db.models import QuerySet
from django.http import HttpRequest, JsonResponse
from django.utils import timezone
from pydantic import ValidationError

from smarter.apps.core.account.models import (
    Budget,
    ResourceConstraint,
    UserProfile,
    user_administers_account,
)
from smarter.apps.core.account.models.budget import is_visible, resolve_resource
from smarter.apps.core.account.models.charge import Actuals, get_daily_actuals
from smarter.apps.core.annotation.models import prefetch_annotations
from smarter.apps.core.annotation.validation import SmarterAnnotationError
from smarter.apps.core.drf.api.web.contract import (
    MAX_EXPIRY_DAYS,
    ApiKeyBudget,
    ApiKeyBudgetOption,
    ApiKeyCreated,
    ApiKeyCreateRequest,
    ApiKeyItem,
    ApiKeyList,
    ApiKeyStatus,
    ApiKeyUpdateRequest,
    ApiKeyUsage,
    ApiKeyUsageDay,
)
from smarter.apps.core.drf.caching import (
    invalidate_all_cached_authtokens_for_user_profile,
)
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.lib import json, logging
from smarter.lib.django.views import SmarterAuthenticatedNeverCachedWebView
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.API_LOGGING])

USAGE_DAYS = 30
"""The days of usage that the manager shows for each key, ending today."""


###############################################################################
# The contract's models
###############################################################################
def key_status(api_key: SmarterAuthToken, now: datetime) -> ApiKeyStatus:
    """
    A key's status.

    :param api_key: The key.
    :param now: The current time.
    :returns: ``expired`` if its expiry has passed, else ``revoked`` if it is inactive, else ``active``.
    """
    expiry = api_key.expiry
    if expiry is not None and expiry <= now:
        return "expired"
    if not api_key.is_active:
        return "revoked"
    return "active"


def usage_start(now: datetime) -> datetime:
    """
    The beginning of the manager's window of usage: local midnight, :data:`USAGE_DAYS` - 1 days ago.

    :param now: The current time.
    :returns: The beginning of the window.
    """
    midnight = timezone.localtime(now).replace(hour=0, minute=0, second=0, microsecond=0)
    retval = midnight - timedelta(days=USAGE_DAYS - 1)
    return retval


def key_usage(by_day: dict[date, Actuals], today: date) -> ApiKeyUsage:
    """
    A key's usage over the last :data:`USAGE_DAYS` days, with one entry per day, oldest first.

    :param by_day: The key's actuals by day, from :func:`~smarter.apps.core.account.models.charge.get_daily_actuals`.
    :param today: The last day.
    :returns: The usage, with a zero entry for each day without charges.
    """
    days: list[ApiKeyUsageDay] = []
    total = Actuals()
    for offset in range(USAGE_DAYS - 1, -1, -1):
        day = today - timedelta(days=offset)
        actuals = by_day.get(day, Actuals())
        total.records += actuals.records
        total.prompt_tokens += actuals.prompt_tokens
        total.completion_tokens += actuals.completion_tokens
        total.total_tokens += actuals.total_tokens
        total.total_cost += actuals.total_cost
        usage_day = ApiKeyUsageDay(
            day=day,
            requests=actuals.records,
            total_tokens=actuals.total_tokens,
            cost=float(actuals.total_cost),
        )
        days.append(usage_day)
    retval = ApiKeyUsage(
        requests=total.records,
        prompt_tokens=total.prompt_tokens,
        completion_tokens=total.completion_tokens,
        total_tokens=total.total_tokens,
        cost=float(total.total_cost),
        days=days,
    )
    return retval


def as_float(value: Optional[Decimal]) -> float:
    """A Decimal, or None, as a float, for JSON."""
    if value is None:
        return 0.0
    return float(value)


def key_budgets(api_key: SmarterAuthToken, now: datetime) -> list[ApiKeyBudget]:
    """
    The budgets attached to a key, with its spending against each.

    :param api_key: The key.
    :param now: The current time.
    :returns: The budgets, by name.
    """
    constraints = ResourceConstraint.objects.filter(resource_locator=api_key.record_locator, is_active=True)
    constraints = constraints.select_related("budget").order_by("budget__name")
    retval: list[ApiKeyBudget] = []
    for constraint in constraints:
        status = constraint.status(now)
        budget: Budget = constraint.budget  # type: ignore[assignment]
        item = ApiKeyBudget(
            id=budget.pk,
            name=budget.name,
            unit=budget.unit,  # type: ignore[arg-type]
            period=budget.period,  # type: ignore[arg-type]
            action=budget.action,  # type: ignore[arg-type]
            periodic_limit=as_float(status["periodic_limit"]),
            periodic_actual=as_float(status["periodic_actual"]),
            periodic_percent=status["periodic_percent"],
            absolute_limit=as_float(status["absolute_limit"]),
            absolute_actual=as_float(status["absolute_actual"]),
            period_end=status["period_end"],
            is_locked=status["is_locked"],
        )
        retval.append(item)
    return retval


def key_item(api_key: SmarterAuthToken, usage: ApiKeyUsage, can_manage: bool, now: datetime) -> ApiKeyItem:
    """
    A key, as the manager shows it, without its secret token.

    :param api_key: The key.
    :param usage: Its usage.
    :param can_manage: Whether the user may revoke, delete and budget it.
    :param now: The current time.
    :returns: The key's item.
    """
    retval = ApiKeyItem(
        key_id=str(api_key.key_id),
        name=api_key.name,
        description=api_key.description or "",
        prefix=api_key.token_key,
        status=key_status(api_key, now),
        resource_scope=api_key.resource_scope,
        allowed_networks=list(api_key.allowed_networks or []),
        owner=api_key.user.get_username(),
        tags=api_key.tags_list,
        annotations=api_key.annotations,
        created_at=api_key.created,
        expires_at=api_key.expiry,
        last_used_at=api_key.last_used_at,
        can_manage=can_manage,
        usage=usage,
        budgets=key_budgets(api_key, now),
    )
    return retval


def requested_expiry(body: ApiKeyCreateRequest, now: datetime) -> tuple[Optional[timedelta], str]:
    """
    How long a key that a request issues is valid: ``expiresInDays``, or until the end of the day ``expiresOn``, UTC.

    :param body: The request.
    :param now: The current time.
    :returns: The time until the key expires, or None for never; and an error message for an expiry that is in
        the past or too far away, else an empty string.
    """
    if body.expires_in_days:
        return timedelta(days=body.expires_in_days), ""
    if body.expires_on is None:
        return None, ""
    end_of_day = datetime.combine(body.expires_on + timedelta(days=1), time.min, tzinfo=dt_timezone.utc)
    expiry = end_of_day - now
    if expiry <= timedelta(0):
        return None, "expiresOn is in the past."
    if expiry > timedelta(days=MAX_EXPIRY_DAYS + 1):
        return None, f"expiresOn is more than {MAX_EXPIRY_DAYS} days away."
    return expiry, ""


def attachable_budgets(user_profile: UserProfile) -> list[ApiKeyBudgetOption]:
    """
    The budgets that a user may attach to a key: those that they may read.

    :param user_profile: The user's profile.
    :returns: The budgets, by name.
    """
    retval: list[ApiKeyBudgetOption] = []
    for budget in Budget.objects.order_by("name"):
        if not budget.is_readable_by(user_profile.user):
            continue
        option = ApiKeyBudgetOption(
            id=budget.pk,
            name=budget.name,
            description=budget.description or "",
            unit=budget.unit,  # type: ignore[arg-type]
            period=budget.period,  # type: ignore[arg-type]
            periodic_limit=as_float(budget.periodic_limit),
            absolute_limit=as_float(budget.absolute_limit),
        )
        retval.append(option)
    return retval


def may_scope_to(user_profile: UserProfile, resource_locator: str) -> bool:
    """
    Whether a user may issue a key scoped to a resource: one that exists, has an owner, and that they may see.

    :param user_profile: The user's profile.
    :param resource_locator: The resource's record locator.
    :returns: True if they may.
    """
    resource = resolve_resource(resource_locator)
    if resource is None:
        return False
    if not isinstance(getattr(resource, "user_profile", None), UserProfile):
        return False
    retval = is_visible(user_profile, resource_locator)
    return retval


###############################################################################
# Views
###############################################################################
class ApiKeyManagerViewBase(SmarterAuthenticatedNeverCachedWebView):
    """The base class of the manager's views: the keys that the user may read and manage, and JSON errors."""

    def readable_keys(self) -> QuerySet[SmarterAuthToken]:
        """The keys that the user may read."""
        user = self.user_profile.user  # type: ignore[union-attr]
        retval = SmarterAuthToken.objects.with_read_permission_for(user).select_related("user")
        return retval  # type: ignore[return-value]

    def managed_key(self, key_id: str) -> Optional[SmarterAuthToken]:
        """
        A key that the user may manage.

        :param key_id: The key's public identifier.
        :returns: The key, or None if there is none that the user may manage.
        """
        user = self.user_profile.user  # type: ignore[union-attr]
        managed = SmarterAuthToken.objects.with_ownership_permission_for(user)
        retval = managed.filter(key_id=key_id).select_related("user").first()
        return retval  # type: ignore[return-value]

    def key_json(self, api_key: SmarterAuthToken) -> ApiKeyItem:
        """A key's item, with its usage, for a response about that key alone."""
        now = timezone.now()
        by_day = get_daily_actuals([api_key.record_locator], usage_start(now))
        usage = key_usage(by_day[api_key.record_locator], timezone.localdate(now))
        retval = key_item(api_key, usage, can_manage=True, now=now)
        return retval

    @staticmethod
    def error(message: str, status: HTTPStatus) -> JsonResponse:
        """A JSON error response."""
        return JsonResponse({"error": message}, status=status)

    def changed(self) -> None:
        """Invalidate the user's cached keys, after a change."""
        invalidate_all_cached_authtokens_for_user_profile(user_profile=self.user_profile)  # type: ignore[arg-type]


class ApiKeyManagerView(ApiKeyManagerViewBase):
    """The manager's keys, and issuing a key."""

    def get(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Return the keys that the user may read, optionally only those scoped to one resource, or only one key.

        :param request: The request, whose ``scope`` query parameter is a record locator, and whose ``key``
            query parameter is a key's public identifier.
        :returns: An :class:`~smarter.apps.core.drf.api.web.contract.ApiKeyList`, as JSON.
        """
        user_profile: UserProfile = self.user_profile  # type: ignore[assignment]
        scope = request.GET.get("scope", "")
        keys = self.readable_keys()
        if scope:
            keys = keys.filter(resource_scope=scope)
        key_id = request.GET.get("key", "")
        if key_id:
            try:
                keys = keys.filter(key_id=uuid.UUID(key_id))
            except ValueError:
                keys = keys.none()
        keys = keys.order_by("-created").prefetch_related("tags")  # type: ignore[misc]
        api_keys = list(keys)
        # one query for every key's annotations, not one per key.
        prefetch_annotations(api_keys)
        managed_ids = set(
            SmarterAuthToken.objects.with_ownership_permission_for(user_profile.user)
            .filter(key_id__in=[api_key.key_id for api_key in api_keys])
            .values_list("key_id", flat=True)
        )
        now = timezone.now()
        today = timezone.localdate(now)
        locators = [api_key.record_locator for api_key in api_keys]
        actuals = get_daily_actuals(locators, usage_start(now))
        objects: list[ApiKeyItem] = []
        for api_key in api_keys:
            usage = key_usage(actuals[api_key.record_locator], today)
            can_manage = api_key.key_id in managed_ids
            objects.append(key_item(api_key, usage, can_manage, now))
        can_create = user_administers_account(user_profile.user, user_profile)
        if scope and not may_scope_to(user_profile, scope):
            can_create = False
        response = ApiKeyList(
            objects=objects,
            budgets=attachable_budgets(user_profile),
            usage_days=USAGE_DAYS,
            can_create=can_create,
        )
        return JsonResponse(response.to_json(), status=HTTPStatus.OK)

    def post(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Issue a key, for the user, optionally scoped to one resource.

        :param request: The request, whose body is an :class:`~smarter.apps.core.drf.api.web.contract.ApiKeyCreateRequest`.
        :returns: An :class:`~smarter.apps.core.drf.api.web.contract.ApiKeyCreated`, with the key's secret token, as
            JSON; 400 for an invalid body, 403 if the user may not issue it.
        """
        user_profile: UserProfile = self.user_profile  # type: ignore[assignment]
        try:
            body = ApiKeyCreateRequest.model_validate(json.loads(request.body or b"{}"))
        except (ValueError, ValidationError) as e:
            logger.warning("invalid body from user %s: %s", user_profile.user.pk, e)
            return self.error("Invalid request body.", HTTPStatus.BAD_REQUEST)
        if not user_administers_account(user_profile.user, user_profile):
            return self.error("Only an account's administrators issue API keys.", HTTPStatus.FORBIDDEN)
        if body.resource_scope and not may_scope_to(user_profile, body.resource_scope):
            return self.error(f"{body.resource_scope} not found, or not yours.", HTTPStatus.FORBIDDEN)
        expiry, expiry_error = requested_expiry(body, timezone.now())
        if expiry_error:
            return self.error(expiry_error, HTTPStatus.BAD_REQUEST)
        try:
            api_key, token = SmarterAuthToken.objects.create(
                user=user_profile.user,
                user_profile=user_profile,
                expiry=expiry,
                name=body.name,
                description=body.description,
                resource_scope=body.resource_scope,
                allowed_networks=body.allowed_networks,
                tags=body.tags,
                annotations=body.annotations,
            )
        except SmarterAnnotationError as e:
            logger.warning("invalid annotations from user %s: %s", user_profile.user.pk, e)
            return self.error(str(e), HTTPStatus.BAD_REQUEST)
        self.changed()
        logger.info(
            "user %s issued API key %s, scope %s",
            user_profile.user.pk,
            api_key.key_id,
            body.resource_scope or "(none)",
        )
        response = ApiKeyCreated(api_key=self.key_json(api_key), token=token)
        return JsonResponse(response.to_json(), status=HTTPStatus.CREATED)


class ApiKeyManagerKeyView(ApiKeyManagerViewBase):
    """Revoke, activate or delete one key."""

    def patch(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Revoke a key, or activate it again, or change the networks that it may be used from.

        :param request: The request, whose body is an :class:`~smarter.apps.core.drf.api.web.contract.ApiKeyUpdateRequest`.
        :returns: The key's :class:`~smarter.apps.core.drf.api.web.contract.ApiKeyItem`, as JSON; 400 for an invalid body,
            404 if the user may not manage it.
        """
        api_key = self.managed_key(str(kwargs.get("key_id")))
        if api_key is None:
            return self.error("API key not found.", HTTPStatus.NOT_FOUND)
        try:
            body = ApiKeyUpdateRequest.model_validate(json.loads(request.body or b"{}"))
        except (ValueError, ValidationError) as e:
            logger.warning("invalid body for API key %s: %s", api_key.key_id, e)
            return self.error("Invalid request body.", HTTPStatus.BAD_REQUEST)
        if body.allowed_networks is not None:
            api_key.allowed_networks = body.allowed_networks
            api_key.save(update_fields=["allowed_networks"])
            logger.info("API key %s may be used from %s network(s)", api_key.key_id, len(body.allowed_networks))
        if body.is_active is True:
            api_key.activate()
        if body.is_active is False:
            api_key.deactivate()
        self.changed()
        logger.info("API key %s is_active=%s", api_key.key_id, api_key.is_active)
        return JsonResponse(self.key_json(api_key).to_json(), status=HTTPStatus.OK)

    def delete(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Delete a key.

        Its budgets are detached when it is deleted (see :mod:`smarter.apps.core.drf.receivers`).

        :param request: The request.
        :returns: 204 with an empty JSON body; 404 if the user may not manage the key.
        """
        api_key = self.managed_key(str(kwargs.get("key_id")))
        if api_key is None:
            return self.error("API key not found.", HTTPStatus.NOT_FOUND)
        key_id = api_key.key_id
        api_key.delete()
        self.changed()
        logger.info("deleted API key %s", key_id)
        return JsonResponse({}, status=HTTPStatus.OK)


class ApiKeyManagerBudgetView(ApiKeyManagerViewBase):
    """Attach a budget to a key, or detach it."""

    def budget(self, budget_id: int) -> Optional[Budget]:
        """
        A budget that the user may read.

        :param budget_id: The budget's id.
        :returns: The budget, or None.
        """
        budget = Budget.objects.filter(pk=budget_id).first()
        if budget is None:
            return None
        if not budget.is_readable_by(self.user_profile.user):  # type: ignore[union-attr]
            return None
        return budget

    def post(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Attach a budget to a key, from now.

        :param request: The request.
        :returns: The key's :class:`~smarter.apps.core.drf.api.web.contract.ApiKeyItem`, as JSON; 404 if the user may not
            manage the key, or read the budget.
        """
        api_key = self.managed_key(str(kwargs.get("key_id")))
        budget = self.budget(int(kwargs.get("budget_id", 0)))
        if api_key is None or budget is None:
            return self.error("API key or budget not found.", HTTPStatus.NOT_FOUND)
        budget.attach(api_key)
        logger.info("attached budget %s to API key %s", budget.pk, api_key.key_id)
        return JsonResponse(self.key_json(api_key).to_json(), status=HTTPStatus.OK)

    def delete(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Detach a budget from a key, and remove its locks on the key.

        :param request: The request.
        :returns: The key's :class:`~smarter.apps.core.drf.api.web.contract.ApiKeyItem`, as JSON; 404 if the user may not
            manage the key, or read the budget.
        """
        api_key = self.managed_key(str(kwargs.get("key_id")))
        budget = self.budget(int(kwargs.get("budget_id", 0)))
        if api_key is None or budget is None:
            return self.error("API key or budget not found.", HTTPStatus.NOT_FOUND)
        budget.detach(api_key)
        logger.info("detached budget %s from API key %s", budget.pk, api_key.key_id)
        return JsonResponse(self.key_json(api_key).to_json(), status=HTTPStatus.OK)


__all__ = [
    "USAGE_DAYS",
    "ApiKeyManagerBudgetView",
    "ApiKeyManagerKeyView",
    "ApiKeyManagerView",
    "ApiKeyManagerViewBase",
    "attachable_budgets",
    "key_budgets",
    "key_item",
    "key_status",
    "key_usage",
    "may_scope_to",
    "usage_start",
]
