# pylint: disable=W0613
"""
The API key manager: the API with which people issue, limit and revoke their API keys in the web console.

An API key is a password for a program. Its owner has to answer a few questions about it over time. How do I give my new
script access? What does it cost? How do I stop the key of a laptop that was stolen, without breaking everything else?
This module has the endpoints behind the pages that answer them: the console's API Keys page, and the API Keys tab of a
Proxy, which shows only the keys that may call that Proxy.

**What it provides**

The endpoints are mounted at ``/api/web/authtoken/keys/``. The bodies of their requests and responses are the models of
:mod:`smarter.apps.core.drf.api.web.contract`.

- ``GET keys/`` lists the keys that the user may read, each with its budgets and its usage in the last
  :data:`USAGE_DAYS` days, and the budgets that the user may attach. ``?scope=<record locator>`` limits the list to the
  keys of one resource, and ``?key=<key_id>`` to one key.
- ``POST keys/`` issues a key. Its response is the only one that contains the key's secret token.
- ``PATCH keys/<key_id>/`` revokes a key, activates it again, or changes the networks from which it may be used.
- ``DELETE keys/<key_id>/`` deletes a key.
- ``POST`` and ``DELETE keys/<key_id>/budgets/<budget_id>/`` attach a budget to a key, and detach it.

**How it works**

For example, a teacher issues a key with which a class assignment may call the Proxy ``openai``, and nothing else:

1. The Proxy's API Keys tab sends a POST request with ``{"name": "assignment_1", "expiresInDays": 60, "resourceScope":
   "<the Proxy's record locator>"}``.
2. :meth:`ApiKeyManagerView.post` validates the body. :func:`may_scope_to` checks that the teacher may see the Proxy,
   and :func:`requested_expiry` converts the 60 days into a duration.
3. The manager of :class:`~smarter.apps.core.drf.models.SmarterAuthToken` creates the key, and returns it with its
   token. Only a digest of the token is saved.
4. :func:`key_item` describes the key, and the response adds the token, which the teacher copies now or never.
5. A few weeks later, the token is in a public repository. The teacher revokes the key, which sends a PATCH request with
   ``{"isActive": false}``, and the next request with that token is refused.

**Rules**

- Users issue keys only for themselves, and a scoped key only for a resource that they may see.
- A key can be changed and deleted by its owner, by the administrators of its account, and by superusers. For anyone
  else, the response is ``404``, as for a key that doesn't exist.
- LLM usage that a key authenticates is charged to the key too, and refused while one of the key's budgets forbids it.
- In a course's account, a student has at most one active key: a new one deletes the others. See
  :meth:`~smarter.apps.core.drf.models.SmarterAuthToken.replace_student_keys`.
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
)
from smarter.apps.core.account.models.budget import is_visible, resolve_resource
from smarter.apps.core.account.models.charge import Actuals, get_daily_actuals
from smarter.apps.core.account.views.base import SmarterAuthenticatedNeverCachedWebView
from smarter.apps.core.annotation.models import prefetch_annotations
from smarter.apps.core.annotation.validation import SmarterAnnotationError
from smarter.apps.core.drf.caching import (
    invalidate_all_cached_authtokens_for_user_profile,
)
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.lib import json, logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .contract import (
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

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.API_LOGGING])

USAGE_DAYS = 30
"""The number of days of usage that the manager shows for each key, including today."""


###############################################################################
# The contract's models
###############################################################################
def key_status(api_key: SmarterAuthToken, now: datetime) -> ApiKeyStatus:
    """
    Return whether a key works, as the console shows it.

    :param api_key: The key.
    :param now: The current time.
    :returns: ``expired`` if its expiry has passed, otherwise ``revoked`` if it is inactive, otherwise ``active``.
    """
    expiry = api_key.expiry
    if expiry is not None and expiry <= now:
        return "expired"
    if not api_key.is_active:
        return "revoked"
    return "active"


def usage_start(now: datetime) -> datetime:
    """
    Return the start of the period of usage that the manager shows.

    :param now: The current time.
    :returns: Local midnight, :data:`USAGE_DAYS` - 1 days ago, so that the period includes today.
    """
    midnight = timezone.localtime(now).replace(hour=0, minute=0, second=0, microsecond=0)
    retval = midnight - timedelta(days=USAGE_DAYS - 1)
    return retval


def key_usage(by_day: dict[date, Actuals], today: date) -> ApiKeyUsage:
    """
    Return a key's usage in the last :data:`USAGE_DAYS` days, with one entry for each day, oldest first.

    :param by_day: The key's charges by day, from :func:`~smarter.apps.core.account.models.charge.get_daily_actuals`.
    :param today: The last day of the period.
    :returns: The usage, with an entry of zeros for each day without charges.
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
    """
    Convert a Decimal to a float, which JSON can represent.

    :param value: The amount, or None.
    :returns: The amount, or 0.0 for None.
    """
    if value is None:
        return 0.0
    return float(value)


def key_budgets(api_key: SmarterAuthToken, now: datetime) -> list[ApiKeyBudget]:
    """
    Return the active budgets of a key, with what the key has spent against each.

    :param api_key: The key.
    :param now: The current time, which determines the current billing period.
    :returns: The budgets, in the order of their names.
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
    Return the description of a key that the manager shows, without its secret token.

    :param api_key: The key.
    :param usage: The key's usage.
    :param can_manage: Whether the user may revoke, delete and budget the key.
    :param now: The current time, from which the status and the budgets' periods are determined.
    :returns: The key's description.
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
    Return the period for which a requested key is valid.

    :param body: The request, with ``expiresInDays``, with ``expiresOn``, whose day is included and ends at midnight
        UTC, or with neither.
    :param now: The current time.
    :returns: The time until the key expires, or None if it never does, and an error message, which is empty unless
        ``expiresOn`` is in the past or too far in the future.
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
    Return the budgets that a user may attach to a key, which are those that they may read.

    :param user_profile: The user's profile.
    :returns: The budgets, in the order of their names.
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
    Return whether a user may issue a key that is scoped to a resource.

    :param user_profile: The user's profile.
    :param resource_locator: The resource's record locator.
    :returns: True if the resource exists, has an owner, and may be seen by the user.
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
    """
    The base class of the manager's three views, which finds the keys that the user may read or manage.

    Only a key's owner, an administrator of its account or a superuser may read or change it. For anyone else,
    including the other members of the account, the key doesn't exist.

    A subclass finds keys with :meth:`readable_keys` or :meth:`managed_key`, answers with :meth:`key_json` or
    :meth:`error`, and calls :meth:`changed` after it has changed a key. The base class requires that the user is signed
    in, and prevents responses from being cached.
    """

    def readable_keys(self) -> QuerySet[SmarterAuthToken]:
        """
        Return the keys that the user may read: their own, and those of the accounts that they administer.

        :returns: The keys, with their owners.
        """
        user = self.user_profile.user  # type: ignore[union-attr]
        retval = SmarterAuthToken.objects.with_read_permission_for(user).select_related("user")
        return retval  # type: ignore[return-value]

    def managed_key(self, key_id: str) -> Optional[SmarterAuthToken]:
        """
        Return a key, if the user may manage it.

        :param key_id: The key's public id.
        :returns: The key, or None if it does not exist or the user may not manage it.
        """
        user = self.user_profile.user  # type: ignore[union-attr]
        managed = SmarterAuthToken.objects.with_ownership_permission_for(user)
        retval = managed.filter(key_id=key_id).select_related("user").first()
        return retval  # type: ignore[return-value]

    def key_json(self, api_key: SmarterAuthToken) -> ApiKeyItem:
        """
        Return the description of a key that the user manages, with its usage.

        :param api_key: The key.
        :returns: The key's description, for a response about that key alone.
        """
        now = timezone.now()
        by_day = get_daily_actuals([api_key.record_locator], usage_start(now))
        usage = key_usage(by_day[api_key.record_locator], timezone.localdate(now))
        retval = key_item(api_key, usage, can_manage=True, now=now)
        return retval

    @staticmethod
    def error(message: str, status: HTTPStatus) -> JsonResponse:
        """
        Return an error as JSON.

        :param message: The message, which the web console displays to the user.
        :param status: The HTTP status.
        :returns: The response, ``{"error": message}``.
        """
        return JsonResponse({"error": message}, status=status)

    def changed(self) -> None:
        """Discard the cached API keys of the user who made the request, after a change."""
        invalidate_all_cached_authtokens_for_user_profile(user_profile=self.user_profile)  # type: ignore[arg-type]


class ApiKeyManagerView(ApiKeyManagerViewBase):
    """
    Lists the API keys that the user may read, and issues new ones: ``/api/web/authtoken/keys/``.

    - ``GET`` returns an :class:`~smarter.apps.core.drf.api.web.contract.ApiKeyList`, from which the console builds the
      page: the keys, with their usage and budgets, and the budgets that the user may attach.
    - ``POST`` issues a key that belongs to the user, and returns an
      :class:`~smarter.apps.core.drf.api.web.contract.ApiKeyCreated`, the only response that contains a key's secret
      token.

    Any user who is signed in may call both.
    """

    def get(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Return the keys that the user may read, newest first.

        The usage and annotations of all of the keys are each read with one query, not one per key.

        :param request: The request. Its ``scope`` query parameter, a record locator, limits the result to the keys of
            one resource, and ``key`` to the key with that public id. A malformed ``key`` matches nothing.
        :param args: Additional positional arguments, which are ignored.
        :param kwargs: Additional keyword arguments, which are ignored.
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
        can_create = not scope or may_scope_to(user_profile, scope)
        response = ApiKeyList(
            objects=objects,
            budgets=attachable_budgets(user_profile),
            usage_days=USAGE_DAYS,
            can_create=can_create,
        )
        return JsonResponse(response.to_json(), status=HTTPStatus.OK)

    def post(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Issue a key that belongs to the user.

        :param request: The request, whose body is an
            :class:`~smarter.apps.core.drf.api.web.contract.ApiKeyCreateRequest`.
        :param args: Additional positional arguments, which are ignored.
        :param kwargs: Additional keyword arguments, which are ignored.
        :returns: ``201`` with an :class:`~smarter.apps.core.drf.api.web.contract.ApiKeyCreated`, which contains the
            secret token; ``400`` if the body, the expiry or an annotation is not valid; or ``403`` if the user may not
            issue a key for the requested resource.
        """
        user_profile: UserProfile = self.user_profile  # type: ignore[assignment]
        try:
            body = ApiKeyCreateRequest.model_validate(json.loads(request.body or b"{}"))
        except (ValueError, ValidationError) as e:
            logger.warning("invalid body from user %s: %s", user_profile.user.pk, e)
            return self.error("Invalid request body.", HTTPStatus.BAD_REQUEST)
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
    """
    Changes or deletes one API key: ``/api/web/authtoken/keys/<key_id>/``.

    - ``PATCH`` revokes the key, activates it again, or changes the networks from which it may be used. Revoking is the
      safe choice when it isn't certain what uses the key, because it can be undone.
    - ``DELETE`` deletes the key permanently. The program that has the token can't use Smarter again without a new key.

    The user must be the key's owner, an administrator of its account, or a superuser. For anyone else, the response is
    ``404``.
    """

    def patch(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Revoke a key, activate it again, or change the networks from which it may be used.

        In a course's account, activating a key deletes the student's other keys in that account.

        :param request: The request, whose body is an
            :class:`~smarter.apps.core.drf.api.web.contract.ApiKeyUpdateRequest`.
        :param args: Additional positional arguments, which are ignored.
        :param kwargs: The URL's ``key_id``.
        :returns: The key's :class:`~smarter.apps.core.drf.api.web.contract.ApiKeyItem`, as JSON; ``400`` if the body is
            not valid; or ``404`` if the user may not manage the key.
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
        Delete a key, which also detaches its budgets.

        The receivers in :mod:`smarter.apps.core.drf.receivers` detach the budgets.

        :param request: The request.
        :param args: Additional positional arguments, which are ignored.
        :param kwargs: The URL's ``key_id``.
        :returns: ``200`` with an empty JSON object, or ``404`` if the user may not manage the key.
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
    """
    Attaches a budget to an API key, or detaches it: ``/api/web/authtoken/keys/<key_id>/budgets/<budget_id>/``.

    A budget limits what the program that has the key may spend, for example to $10 per month.

    - ``POST`` attaches the budget, so that the platform enforces its limits on the key's requests.
    - ``DELETE`` detaches the budget, and removes the lock with which it may be blocking the key.

    The user must be allowed to manage the key and to read the budget. Otherwise, the response is ``404``. The view
    never creates or changes a budget, which only a superuser may do.
    """

    def budget(self, budget_id: int) -> Optional[Budget]:
        """
        Return a budget, if the user may read it.

        :param budget_id: The budget's id.
        :returns: The budget, or None if it does not exist or the user may not read it.
        """
        budget = Budget.objects.filter(pk=budget_id).first()
        if budget is None:
            return None
        if not budget.is_readable_by(self.user_profile.user):  # type: ignore[union-attr]
            return None
        return budget

    def post(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Attach a budget to a key.

        The key's spending is counted from now, or from the first time that the budget was attached, if it still is.

        :param request: The request.
        :param args: Additional positional arguments, which are ignored.
        :param kwargs: The URL's ``key_id`` and ``budget_id``.
        :returns: The key's :class:`~smarter.apps.core.drf.api.web.contract.ApiKeyItem`, as JSON, or ``404`` if the user
            may not manage the key or read the budget.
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
        Detach a budget from a key, and remove the budget's locks on the key.

        :param request: The request.
        :param args: Additional positional arguments, which are ignored.
        :param kwargs: The URL's ``key_id`` and ``budget_id``.
        :returns: The key's :class:`~smarter.apps.core.drf.api.web.contract.ApiKeyItem`, as JSON, or ``404`` if the user
            may not manage the key or read the budget.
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
