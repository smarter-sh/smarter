"""Test the API of the web console's API key manager, :mod:`smarter.apps.core.drf.api.web.keys`."""

from datetime import date, timedelta
from datetime import timezone as dt_timezone
from decimal import Decimal
from http import HTTPStatus

from django.test import Client
from django.urls import reverse
from django.utils import timezone

from smarter.apps.core.account.models import Budget, Charge, ResourceConstraint
from smarter.apps.core.account.models.charge import Actuals
from smarter.apps.core.account.tests.factories import (
    factory_account_teardown,
    mortal_user_factory,
)
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.drf.api.web.contract import (
    MAX_EXPIRY_DAYS,
    MAX_TAG_LENGTH,
    ApiKeyCreated,
    ApiKeyItem,
    ApiKeyList,
)
from smarter.apps.core.drf.api.web.keys import (
    USAGE_DAYS,
    key_status,
    key_usage,
    may_scope_to,
    usage_start,
)
from smarter.apps.core.drf.api.web.reports.urls import (
    ApiKeyReportsApiWebReverseNames as ReportNames,
)
from smarter.apps.core.drf.api.web.urls import AuthTokenApiWebReverseNames as WebNames
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.lib import json
from smarter.lib.typing import SmarterDictType


def web_url(name: str, **kwargs) -> str:
    """
    Return the url of one of the manager's routes.

    :param name: The route's name, from ``AuthTokenApiWebReverseNames``.
    :param kwargs: The route's parameters, e.g. ``key_id``.
    :returns: The url's path.
    """
    return reverse(f"{WebNames.namespace}:{name}", kwargs=kwargs or None)


class TestApiKeyManagerFunctions(TestAccountMixin):
    """
    Test the functions that calculate an API key's status, its usage and the resources that it may be limited to.

    The manager shows each key with a status and a chart of its recent usage. A key that has expired is shown as expired
    even if it was also revoked, because activating it again wouldn't help. The usage has every day of the window,
    including those without charges. A key may be limited only to a resource that its owner may see.

    The tests call the functions directly, not through the API.
    """

    def test_key_status(self):
        """A key past its expiry is expired; otherwise an inactive key is revoked, and any other is active."""
        api_key, _ = SmarterAuthToken.objects.create(  # type: ignore[misc]
            user_profile=self.user_profile, user=self.admin_user, name=f"status_{self.hash_suffix}"
        )
        self.addCleanup(api_key.delete)
        now = timezone.now()
        self.assertEqual(key_status(api_key, now), "active")
        api_key.is_active = False
        self.assertEqual(key_status(api_key, now), "revoked")
        api_key.expiry = now - timedelta(minutes=1)
        self.assertEqual(key_status(api_key, now), "expired")

    def test_key_usage_fills_every_day(self):
        """The usage has one entry per day of the window, oldest first, with zeros for days without charges."""
        today = date(2026, 12, 8)
        by_day = {
            today: Actuals(records=2, prompt_tokens=10, completion_tokens=5, total_tokens=15, total_cost=Decimal("0.5"))
        }
        usage = key_usage(by_day, today)
        self.assertEqual(len(usage.days), USAGE_DAYS)
        self.assertEqual(usage.days[-1].day, today)
        self.assertEqual(usage.days[0].day, today - timedelta(days=USAGE_DAYS - 1))
        self.assertEqual(usage.days[0].requests, 0)
        self.assertEqual((usage.requests, usage.total_tokens, usage.cost), (2, 15, 0.5))

    def test_usage_start_is_local_midnight(self):
        """The window starts at local midnight, ``USAGE_DAYS - 1`` days ago."""
        now = timezone.now()
        start = timezone.localtime(usage_start(now))
        self.assertEqual((start.hour, start.minute, start.second), (0, 0, 0))
        self.assertEqual(timezone.localdate(now) - start.date(), timedelta(days=USAGE_DAYS - 1))

    def test_may_scope_to(self):
        """A key may be limited to a resource that the user may see, but not to an unknown one or to an account."""
        resource, _ = SmarterAuthToken.objects.create(  # type: ignore[misc]
            user_profile=self.user_profile, user=self.admin_user, name=f"resource_{self.hash_suffix}"
        )
        self.addCleanup(resource.delete)
        self.assertTrue(may_scope_to(self.user_profile, resource.record_locator))
        self.assertFalse(may_scope_to(self.user_profile, "smarterauthtoken-00000000-0000-0000-0000-000000000000"))
        self.assertFalse(may_scope_to(self.user_profile, self.account.record_locator))


class TestApiKeyManagerApi(TestAccountMixin):
    """
    Test the API with which the web console lists, issues, revokes, deletes and budgets API keys.

    The manager is where a person creates a key for a program and limits it: to one resource, to certain networks, to an
    expiry date or to a budget. The key's token is returned only by the request that issues it, because Smarter doesn't
    store it. Users manage only their own keys. Invalid input is a 400, a resource that the user may not use a 403, and
    an unknown key or budget a 404.

    :meth:`setUp` signs in the account's admin, and creates a budget and an API key, which serves as the resource that
    other keys are limited to. :meth:`create` issues a key through the API.
    """

    def setUp(self):
        super().setUp()
        self.client = Client()
        self.client.force_login(self.admin_user)
        self.addCleanup(self.client.logout)
        self.addCleanup(SmarterAuthToken.objects.filter(user_profile=self.user_profile, name__startswith="mgr_").delete)
        self.scope_resource, _ = SmarterAuthToken.objects.create(  # type: ignore[misc]
            user_profile=self.user_profile, user=self.admin_user, name="mgr_scope_resource"
        )
        self.budget = Budget.objects.create(name=f"mgr_budget_{self.hash_suffix}", periodic_limit=Decimal("25"))
        self.addCleanup(self.budget.delete)

    def create(self, **body) -> ApiKeyCreated:
        """
        Issue a key through the API.

        :param body: The fields of the request, e.g. ``name`` and ``resourceScope``.
        :returns: The response, which has the new key and its token.
        """
        response = self.client.post(web_url(WebNames.keys), data=json.dumps(body), content_type="application/json")
        self.assertEqual(response.status_code, HTTPStatus.CREATED, response.content)
        return ApiKeyCreated.model_validate(response.json())

    def test_paths(self):
        """The manager's list of keys is at ``/api/web/authtoken/keys/``."""
        self.assertEqual(web_url(WebNames.keys), "/api/web/authtoken/keys/")

    def test_issue_a_scoped_key_with_an_expiry(self):
        """The response has the new key's token, and the key has the requested scope and an expiry."""
        created = self.create(
            name="mgr_issued",
            description="for a notebook",
            expiresInDays=30,
            resourceScope=self.scope_resource.record_locator,
        )
        self.assertTrue(created.token.startswith(created.api_key.prefix))
        api_key = SmarterAuthToken.objects.get(key_id=created.api_key.key_id)
        self.assertEqual(api_key.resource_scope, self.scope_resource.record_locator)
        self.assertTrue(api_key.validate_token(created.token))
        self.assertIsNotNone(api_key.expiry)
        self.assertEqual(created.api_key.status, "active")
        self.assertEqual(len(created.api_key.usage.days), USAGE_DAYS)

    def test_issue_a_key_with_tags_annotations_and_a_last_day(self):
        """A key keeps its tags and annotations, and ``expiresOn`` lets it work until the end of that day, UTC."""
        last_day = timezone.now().date() + timedelta(days=10)
        created = self.create(
            name="mgr_tagged",
            tags=[" team-data ", "notebook", "notebook", ""],
            annotations={"acme.com/cost-center": "4410"},
            expiresOn=last_day.isoformat(),
        )
        self.assertEqual(created.api_key.tags, ["notebook", "team-data"])
        self.assertEqual(created.api_key.annotations, {"acme.com/cost-center": "4410"})
        api_key = SmarterAuthToken.objects.get(key_id=created.api_key.key_id)
        self.assertEqual(api_key.tags_list, ["notebook", "team-data"])
        self.assertEqual(api_key.annotations, {"acme.com/cost-center": "4410"})
        expiry = api_key.expiry.astimezone(dt_timezone.utc)
        self.assertEqual(expiry.date(), last_day + timedelta(days=1))
        self.assertEqual((expiry.hour, expiry.minute), (0, 0))
        listed = ApiKeyList.model_validate(self.client.get(web_url(WebNames.keys)).json())
        items = {item.key_id: item for item in listed.objects}
        self.assertEqual(items[created.api_key.key_id].annotations, {"acme.com/cost-center": "4410"})

    def test_invalid_expiry_tags_and_annotations(self):
        """Two expiries, a last day that is past or too distant, a long tag and an invalid annotation are 400s."""
        today = timezone.now().date()
        bodies: list[SmarterDictType] = [
            {"name": "mgr_two_expiries", "expiresInDays": 3, "expiresOn": (today + timedelta(days=3)).isoformat()},
            {"name": "mgr_past", "expiresOn": (today - timedelta(days=2)).isoformat()},
            {"name": "mgr_distant", "expiresOn": (today + timedelta(days=MAX_EXPIRY_DAYS + 5)).isoformat()},
            {"name": "mgr_long_tag", "tags": ["x" * (MAX_TAG_LENGTH + 1)]},
            {"name": "mgr_bad_annotation", "annotations": {"not a key!": "value"}},
        ]
        for body in bodies:
            with self.subTest(name=body["name"]):
                response = self.client.post(
                    web_url(WebNames.keys), data=json.dumps(body), content_type="application/json"
                )
                self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST, response.content)
        self.assertFalse(SmarterAuthToken.objects.filter(name="mgr_bad_annotation").exists())

    def test_list_by_scope_with_usage_and_budgets(self):
        """The list has the keys of one scope with their usage and budgets, and the budgets that can be attached."""
        created = self.create(name="mgr_listed", resourceScope=self.scope_resource.record_locator)
        self.create(name="mgr_unscoped")
        api_key = SmarterAuthToken.objects.get(key_id=created.api_key.key_id)
        self.budget.attach(api_key)
        charge = Charge.objects.create(
            resource_locator=api_key.record_locator,
            charge_type="prompt_completion",
            prompt_tokens=7,
            completion_tokens=3,
            total_tokens=10,
            total_cost=Decimal("0.25"),
        )
        self.addCleanup(charge.delete)
        response = self.client.get(web_url(WebNames.keys), {"scope": self.scope_resource.record_locator})
        self.assertEqual(response.status_code, HTTPStatus.OK)
        listed = ApiKeyList.model_validate(response.json())
        self.assertEqual([item.name for item in listed.objects], ["mgr_listed"])
        item = listed.objects[0]
        self.assertTrue(item.can_manage)
        self.assertEqual((item.usage.requests, item.usage.total_tokens), (1, 10))
        self.assertEqual(item.usage.days[-1].cost, 0.25)
        self.assertEqual([budget.name for budget in item.budgets], [self.budget.name])
        self.assertIn(self.budget.name, [budget.name for budget in listed.budgets])
        self.assertTrue(listed.can_create)
        self.assertEqual(listed.usage_days, USAGE_DAYS)

    def test_list_one_key(self):
        """The ``key`` parameter limits the list to one key, and a malformed one returns an empty list."""
        created = self.create(name="mgr_one")
        self.create(name="mgr_other")
        listed = ApiKeyList.model_validate(
            self.client.get(web_url(WebNames.keys), {"key": created.api_key.key_id}).json()
        )
        self.assertEqual([item.name for item in listed.objects], ["mgr_one"])
        listed = ApiKeyList.model_validate(self.client.get(web_url(WebNames.keys), {"key": "not-a-uuid"}).json())
        self.assertEqual(listed.objects, [])

    def test_revoke_and_activate(self):
        """A key is revoked, and activated again."""
        created = self.create(name="mgr_revoked")
        url = web_url(WebNames.key, key_id=created.api_key.key_id)
        response = self.client.patch(url, data=json.dumps({"isActive": False}), content_type="application/json")
        self.assertEqual(ApiKeyItem.model_validate(response.json()).status, "revoked")
        response = self.client.patch(url, data=json.dumps({"isActive": True}), content_type="application/json")
        self.assertEqual(ApiKeyItem.model_validate(response.json()).status, "active")

    def test_issue_and_change_allowed_networks(self):
        """A key's networks are saved in canonical form, can be replaced or removed, and must be valid."""
        created = self.create(name="mgr_networks", allowedNetworks=["8.8.4.7/24", "2001:4860::/32"])
        self.assertEqual(created.api_key.allowed_networks, ["8.8.4.0/24", "2001:4860::/32"])
        url = web_url(WebNames.key, key_id=created.api_key.key_id)
        body = json.dumps({"allowedNetworks": ["13.32.0.0/16"]})
        item = ApiKeyItem.model_validate(self.client.patch(url, data=body, content_type="application/json").json())
        self.assertEqual(item.allowed_networks, ["13.32.0.0/16"])
        self.assertEqual(item.status, "active")
        body = json.dumps({"allowedNetworks": [], "isActive": False})
        item = ApiKeyItem.model_validate(self.client.patch(url, data=body, content_type="application/json").json())
        self.assertEqual(item.allowed_networks, [])
        self.assertEqual(item.status, "revoked")
        refused: tuple[SmarterDictType, ...] = ({"allowedNetworks": ["the office"]}, {})
        for refused_body in refused:
            with self.subTest(body=refused_body):
                response = self.client.patch(url, data=json.dumps(refused_body), content_type="application/json")
                self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST)
        response = self.client.post(
            web_url(WebNames.keys),
            data=json.dumps({"name": "mgr_bad_networks", "allowedNetworks": ["999.1.1.1/8"]}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST)

    def test_attach_and_detach_a_budget(self):
        """A budget is attached to a key, and detached."""
        created = self.create(name="mgr_budgeted")
        url = web_url(WebNames.key_budget, key_id=created.api_key.key_id, budget_id=self.budget.pk)
        item = ApiKeyItem.model_validate(self.client.post(url).json())
        self.assertEqual([budget.name for budget in item.budgets], [self.budget.name])
        self.assertEqual(item.budgets[0].periodic_limit, 25.0)
        item = ApiKeyItem.model_validate(self.client.delete(url).json())
        self.assertEqual(item.budgets, [])

    def test_delete_detaches_budgets(self):
        """Deleting a key deletes it, and detaches its budgets."""
        created = self.create(name="mgr_deleted")
        api_key = SmarterAuthToken.objects.get(key_id=created.api_key.key_id)
        self.budget.attach(api_key)
        response = self.client.delete(web_url(WebNames.key, key_id=created.api_key.key_id))
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertFalse(SmarterAuthToken.objects.filter(key_id=created.api_key.key_id).exists())
        self.assertFalse(ResourceConstraint.objects.filter(resource_locator=api_key.record_locator).exists())

    def test_invalid_requests(self):
        """An invalid body is a 400, a scope that the user may not use a 403, and an unknown key or budget a 404."""
        response = self.client.post(web_url(WebNames.keys), data="not json", content_type="application/json")
        self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST)
        body = json.dumps({"name": "mgr_bad_scope", "resourceScope": self.account.record_locator})
        response = self.client.post(web_url(WebNames.keys), data=body, content_type="application/json")
        self.assertEqual(response.status_code, HTTPStatus.FORBIDDEN)
        unknown = "00000000-0000-0000-0000-000000000000"
        url = web_url(WebNames.key, key_id=unknown)
        self.assertEqual(self.client.delete(url).status_code, HTTPStatus.NOT_FOUND)
        response = self.client.patch(url, data=json.dumps({"isActive": False}), content_type="application/json")
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)
        created = self.create(name="mgr_invalid")
        url = web_url(WebNames.key, key_id=created.api_key.key_id)
        response = self.client.patch(url, data=json.dumps({"isActive": "x"}), content_type="application/json")
        self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST)
        url = web_url(WebNames.key_budget, key_id=created.api_key.key_id, budget_id=0)
        self.assertEqual(self.client.post(url).status_code, HTTPStatus.NOT_FOUND)
        self.assertEqual(self.client.delete(url).status_code, HTTPStatus.NOT_FOUND)

    def test_any_user_issues_their_own_keys(self):
        """A user who administers nothing can issue a key, and manages only their own."""
        user, account, user_profile = mortal_user_factory()
        self.addCleanup(factory_account_teardown, user=user, account=account, user_profile=user_profile)
        client = Client()
        client.force_login(user)
        self.addCleanup(client.logout)
        body = json.dumps({"name": "mgr_mortal"})
        response = client.post(web_url(WebNames.keys), data=body, content_type="application/json")
        self.assertEqual(response.status_code, HTTPStatus.CREATED)
        listed = ApiKeyList.model_validate(client.get(web_url(WebNames.keys)).json())
        self.assertTrue(listed.can_create)
        managed = [item.name for item in listed.objects if item.can_manage]
        self.assertEqual(managed, ["mgr_mortal"])

    def test_a_colleague_cannot_see_a_key(self):
        """Another member of the account finds no trace of a key: not in a list, a report or a clone."""
        key = self.create(name="mgr_secret_project").api_key
        colleague = Client()
        colleague.force_login(self.non_admin_user)
        self.addCleanup(colleague.logout)

        listed = ApiKeyList.model_validate(colleague.get(web_url(WebNames.keys)).json())
        self.assertEqual(listed.objects, [])
        one = ApiKeyList.model_validate(colleague.get(web_url(WebNames.keys), {"key": key.key_id}).json())
        self.assertEqual(one.objects, [])
        rows = colleague.get(web_url(WebNames.listview_all))
        self.assertEqual(rows.status_code, HTTPStatus.OK)
        self.assertNotIn("mgr_secret_project", rows.content.decode())
        clone_url = web_url(WebNames.clone, authtoken_id=key.key_id, new_name="mgr_copied")
        self.assertEqual(colleague.post(clone_url).status_code, HTTPStatus.NOT_FOUND)
        report_url = reverse(f"{ReportNames.namespace}:{ReportNames.usage}", kwargs={"key_id": key.key_id})
        self.assertEqual(colleague.get(report_url).status_code, HTTPStatus.NOT_FOUND)
