# pylint: disable=wrong-import-position
"""Test :mod:`smarter.apps.core.identity.manifest.brokers.budget`, the broker of Budget manifests."""

import glob
import os
from decimal import Decimal
from unittest.mock import PropertyMock, patch

from django.http import HttpRequest
from pydantic import ValidationError

from smarter.apps.backoffice.llmtool.models import PluginMeta
from smarter.apps.core.account.models import Budget
from smarter.apps.core.account.models.budget import nameable_kinds, resource_model
from smarter.apps.core.account.models.metadata_with_ownership import (
    MetaDataWithOwnershipModel,
)
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.apps.core.identity.manifest.brokers.budget import (
    SAMBudgetBroker,
    SAMBudgetBrokerError,
)
from smarter.apps.core.identity.manifest.models.budget.model import SAMBudget
from smarter.apps.core.identity.manifest.models.budget.spec import (
    RESOURCE_KINDS,
    SAMBudgetSpecConfig,
    SAMBudgetSpecResource,
)
from smarter.apps.core.manifest.tests.test_broker_base import TestSAMBrokerBaseClass
from smarter.apps.core.platform.sam.kinds import SAMKinds, names_of_kind
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.common.exceptions import SmarterValueError
from smarter.common.utils import get_readonly_yaml_file
from smarter.lib import json, logging
from smarter.lib.manifest.broker import (
    SAMBrokerNotFoundError,
    SAMBrokerNotImplementedError,
    SAMBrokerNotReadyError,
)
from smarter.lib.manifest.enum import SAMMetadataKeys
from smarter.lib.manifest.exceptions import SAMValidationError
from smarter.lib.manifest.parsing import parse_manifest
from smarter.lib.typing import SmarterDictType, required

logger = logging.getSmarterLogger(__name__)

HERE = os.path.abspath(os.path.dirname(__file__))
EXAMPLE_MANIFESTS_PATH = os.path.join(HERE, "data", "example-manifests")
"""Copies of the smarter/budgets/ folder of https://github.com/smarter-sh/example-manifests."""


class TestSmarterBudgetBroker(TestSAMBrokerBaseClass):
    """
    Test how a Budget manifest limits resources, who may apply it, and what ``describe()`` reports.

    A Budget is a spending limit, such as $10 per month, that is defined once and attached to any number of resources.
    Its manifest lists them in ``spec.resources``, each by kind and name or by record locator. Applying the manifest
    attaches the budget to the listed resources, and detaches it from all others. Only a superuser may apply or delete a
    budget, but the staff of an account may describe one that is attached to it.

    The class creates an LLMClient, which the test manifest lists together with the account and its ordinary user.
    ``data/budget.yaml`` is a template, which :meth:`manifest_text` completes with their names, and :meth:`broker_for`
    returns a broker for a given manifest and API key. The budgets are real rows, and each test deletes its own.
    Properties and methods are patched only to cause a failure.
    """

    llmclient: LLMClient

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.llmclient = LLMClient.objects.create(
            name=f"test_budget_broker_{cls.hash_suffix}",
            user_profile=cls.user_profile,
            deployed=False,
            app_name="Smarter",
        )

    @classmethod
    def tearDownClass(cls):
        cls.llmclient.delete()
        super().tearDownClass()

    def setUp(self):
        super().setUp()
        self._broker_class = SAMBudgetBroker
        self._here = HERE
        self._manifest_filespec = self.get_data_full_filepath("budget.yaml")
        self.budget_name = f"test_budget_broker_{self.hash_suffix}"
        self.addCleanup(Budget.objects.filter(name=self.budget_name).delete)

    def manifest_text(self, drop_resources: bool = False) -> str:
        """
        Return the test manifest as YAML, with the names of the test's budget, account, user and LLMClient.

        :param drop_resources: Whether to omit the User and the LLMClient, which leaves only the Account.
        :returns: The YAML text.
        """
        with open(self.manifest_filespec, encoding="utf-8") as f:
            text = f.read()
        text = text.format(
            name=self.budget_name,
            account_number=self.account.account_number,
            username=self.non_admin_user.username,
            llmclient_name=self.llmclient.name,
        )
        if drop_resources:
            text = text[: text.index("    - kind: User")]
        return text

    @property
    def manifest_data(self) -> SmarterDictType:
        if not self._manifest_data:
            self._manifest_data = parse_manifest(self.manifest_text())
        return self._manifest_data

    def broker_for(self, text: str, token_key: str = "") -> SAMBudgetBroker:
        """
        Return a broker for a manifest, whose request is authenticated with an API key.

        :param text: The manifest, as YAML.
        :param token_key: The API key. Default: the superuser's.
        :returns: The broker, which is independent of :attr:`broker`.
        """
        request = HttpRequest()
        # a plain dict stands in for the request's read-only HttpHeaders.
        request.headers = {"Authorization": f"Token {token_key or self.token_key}"}  # type: ignore[assignment]
        request._body = text.encode("utf-8")  # pylint: disable=protected-access
        return SAMBudgetBroker(request=request, manifest=parse_manifest(text))

    @property
    def kwargs(self) -> SmarterDictType:
        return {SAMMetadataKeys.NAME.value: self.budget_name}

    def describe(self, broker: SAMBudgetBroker) -> SmarterDictType:
        """
        Return the manifest that a broker's ``describe()`` sends to the client.

        :param broker: The broker, which determines the user who makes the request.
        :returns: The response's ``data``.
        """
        response = broker.describe(broker.request, **self.kwargs)  # type: ignore[arg-type]
        return json.loads(response.content.decode("utf-8"))["data"]

    def test_apply(self):
        """``apply()`` creates the budget, and attaches it to each resource in ``spec.resources``."""
        response = self.broker.apply(self.request, **self.kwargs)
        assert response is not None
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        budget = Budget.objects.get(name=self.budget_name)
        self.assertEqual(budget.periodic_limit, Decimal("10.00"))
        self.assertEqual(budget.absolute_limit, Decimal("100.00"))
        self.assertEqual(budget.message, "You have used this month's AI allowance.")
        self.assertEqual(budget.tags_list, ["test"])
        self.assertEqual(
            set(budget.constraints.values_list("resource_locator", flat=True)),  # type: ignore[attr-defined]
            {self.account.record_locator, self.non_admin_user_profile.record_locator, self.llmclient.record_locator},
        )

    def test_apply_detaches_removed_resources(self):
        """``apply()`` detaches the budget from a resource that was removed from ``spec.resources``."""
        self.broker_for(self.manifest_text()).apply(self.request, **self.kwargs)
        self.broker_for(self.manifest_text(drop_resources=True)).apply(self.request, **self.kwargs)
        budget = Budget.objects.get(name=self.budget_name)
        self.assertEqual(
            list(budget.constraints.values_list("resource_locator", flat=True)),  # type: ignore[attr-defined]
            [self.account.record_locator],
        )

    def test_describe(self):
        """``describe()`` lists each resource by kind and name, with a status for each, none of which is locked."""
        self.broker.apply(self.request, **self.kwargs)
        data = self.describe(self.broker_for(self.manifest_text()))
        self.assertEqual(data["kind"], "Budget")
        self.assertEqual(data["spec"]["config"]["periodicLimit"], "10.00")
        kinds = {(r["kind"], r["name"]) for r in data["spec"]["resources"]}
        self.assertEqual(
            kinds,
            {
                ("Account", self.account.account_number),
                ("User", self.non_admin_user.username),
                ("LLMClient", self.llmclient.name),
            },
        )
        self.assertEqual(len(data["status"]["resources"]), 3)
        self.assertFalse(any(r["isLocked"] for r in data["status"]["resources"]))

    def test_get_and_delete(self):
        """``get()`` returns a list of budgets, and ``delete()`` deletes the budget, which then can't be described."""
        self.broker.apply(self.request, **self.kwargs)
        response = self.broker.get(self.request, **self.kwargs)
        self.assertTrue(self.validate_get(response))
        self.broker.delete(self.request, **self.kwargs)
        self.assertFalse(Budget.objects.filter(name=self.budget_name).exists())
        with self.assertRaises(SAMBrokerNotFoundError):
            self.broker_for(self.manifest_text()).describe(self.request, **self.kwargs)

    def test_example_manifest(self):
        response = self.broker.example_manifest(self.request)
        self.assertTrue(self.validate_example_manifest(response))

    def test_only_superusers_apply(self):
        """Staff who aren't superusers may describe a budget that is attached to their account, but not apply one."""
        # API keys, and so the CLI, are only for staff users.
        self.non_admin_user.is_staff = True
        self.non_admin_user.save()
        self.addCleanup(self.non_admin_user.save)
        self.addCleanup(setattr, self.non_admin_user, "is_staff", False)
        token, key = SmarterAuthToken.objects.create(
            user_profile=self.non_admin_user_profile,
            name=f"test_budget_broker_{self.hash_suffix}",
            user=self.non_admin_user,
            description="Test API Key",
            is_active=True,
        )  # type: ignore
        self.addCleanup(token.delete)
        broker = self.broker_for(self.manifest_text(), token_key=key)
        self.assertFalse(broker.is_superuser)
        with self.assertRaises(SAMBudgetBrokerError):
            broker.apply(broker.request, **self.kwargs)  # type: ignore[arg-type]
        self.assertFalse(Budget.objects.filter(name=self.budget_name).exists())

        self.broker.apply(self.request, **self.kwargs)
        data = self.describe(self.broker_for(self.manifest_text(), token_key=key))
        self.assertEqual(len(data["spec"]["resources"]), 3)

    def test_apply_to_an_api_key(self):
        """A budget is attached to an API key by name, and ``describe()`` lists the key by kind and name."""
        api_key, _ = SmarterAuthToken.objects.create(
            user_profile=self.user_profile,
            name=f"budget_key_{self.hash_suffix}",
            user=self.admin_user,
            description="Test API Key",
        )  # type: ignore
        self.addCleanup(api_key.delete)
        text = self.manifest_text() + f"    - kind: SmarterAuthToken\n      name: {api_key.name}\n"
        self.broker_for(text).apply(self.request, **self.kwargs)
        budget = Budget.objects.get(name=self.budget_name)
        locators = set(budget.constraints.values_list("resource_locator", flat=True))  # type: ignore[attr-defined]
        self.assertIn(api_key.record_locator, locators)
        data = self.describe(self.broker_for(text))
        kinds = {(r["kind"], r["name"]) for r in data["spec"]["resources"]}
        self.assertIn(("AuthToken", api_key.name), kinds)

    def test_apply_to_a_static_plugin(self):
        """A static plugin's current and deprecated kinds are both accepted, and ``describe()`` returns the current one."""
        plugin = PluginMeta.objects.create(
            name=f"budget_plugin_{self.hash_suffix}", user_profile=self.user_profile, plugin_class="static"
        )
        self.addCleanup(PluginMeta.objects.filter(pk=plugin.pk).delete)
        for kind in names_of_kind("StaticPlugin"):
            with self.subTest(kind=kind):
                text = self.manifest_text() + f"    - kind: {kind}\n      name: {plugin.name}\n"
                self.broker_for(text).apply(self.request, **self.kwargs)
                data = self.describe(self.broker_for(text))
                kinds = {(r["kind"], r["name"]) for r in data["spec"]["resources"]}
                self.assertIn(("StaticPlugin", plugin.name), kinds)

    def test_resource_kinds(self):
        """``spec.resources`` accepts only SAM kinds that the broker can find, including every kind of plugin."""
        kinds = set(RESOURCE_KINDS)
        self.assertLessEqual(kinds, set(SAMKinds.all()))
        self.assertLessEqual({plugin.value for plugin in SAMKinds.all_plugins()}, kinds)
        # the broker finds an Account and a User itself.
        found_by_the_broker = {SAMKinds.ACCOUNT.value, SAMKinds.USER.value}
        self.assertEqual(set(RESOURCE_KINDS), set(nameable_kinds()))
        for kind in kinds - found_by_the_broker:
            with self.subTest(kind=kind):
                self.assertTrue(issubclass(resource_model(kind), MetaDataWithOwnershipModel))
        for kind in ("Gadget", SAMKinds.ACCOUNT.value):
            with self.subTest(kind=kind):
                with self.assertRaises(SmarterValueError):
                    resource_model(kind)
        for kind in RESOURCE_KINDS:
            with self.subTest(kind=kind):
                self.assertEqual(SAMBudgetSpecResource(kind=kind, name="x").kind, kind)

    def test_unknown_resource(self):
        """A manifest that lists a resource which doesn't exist is refused, and no budget is saved."""
        text = self.manifest_text().replace(self.llmclient.name, "no_such_llmclient")
        with self.assertRaises(SAMBudgetBrokerError):
            self.broker_for(text).apply(self.request, **self.kwargs)
        self.assertFalse(Budget.objects.filter(name=self.budget_name).exists())

    def test_resource_validation(self):
        """A resource is given by a valid kind and a name, or by its ``recordLocator``, but not by both."""
        SAMBudgetSpecResource(kind="LLMClient", name="x")
        SAMBudgetSpecResource(recordLocator="llmclient-abc")
        for fields in (
            {"kind": "LLMClient"},
            {"kind": "LLMClient", "name": "x", "recordLocator": "a"},
            {"kind": "Nope", "name": "x"},
        ):
            with self.subTest(fields=fields), self.assertRaises((SAMValidationError, ValidationError, ValueError)):
                SAMBudgetSpecResource(**fields)

    def test_limits_are_to_the_cent(self):
        """
        A limit with more than two decimal places is refused.

        The database stores limits to the cent, so 0.0005 used to be saved as 0.00, which means that there is no limit.
        """
        SAMBudgetSpecConfig(periodicLimit=Decimal("0.01"), absoluteLimit=Decimal("100.25"))
        with self.assertRaises(ValidationError):
            SAMBudgetSpecConfig(periodicLimit=Decimal("0.0005"))
        with self.assertRaises(ValidationError):
            SAMBudgetSpecConfig(absoluteLimit=Decimal("1.001"))
        text = self.manifest_text().replace("periodicLimit: 10.00", "periodicLimit: 0.0005")
        self.assertIn("periodicLimit: 0.0005", text)
        with self.assertRaises((SAMValidationError, ValidationError)):
            self.broker_for(text).apply(self.request, **self.kwargs)
        self.assertFalse(Budget.objects.filter(name=self.budget_name).exists())

    def test_example_manifests(self):
        """The published example manifests are valid, have unique names, and list no resources."""
        filespecs = sorted(glob.glob(os.path.join(EXAMPLE_MANIFESTS_PATH, "*.yaml")))
        self.assertGreaterEqual(len(filespecs), 6)
        names = []
        for filespec in filespecs:
            with self.subTest(filespec=os.path.basename(filespec)):
                manifest = SAMBudget(**get_readonly_yaml_file(filespec))
                self.assertEqual(manifest.kind, "Budget")
                self.assertEqual(manifest.spec.resources, [])
                names.append(manifest.metadata.name)
        self.assertEqual(len(names), len(set(names)))

    def test_resolve_locator_not_found(self):
        """A record locator, Account, User or account number that doesn't exist is refused."""
        broker = self.broker_for(self.manifest_text())
        for resource in (
            SAMBudgetSpecResource(recordLocator="llmclient-rbm90aGluZ3x"),
            SAMBudgetSpecResource(kind="Account", name="9999-9999-9999"),
            SAMBudgetSpecResource(kind="User", name="no_such_user", accountNumber=self.account.account_number),
            SAMBudgetSpecResource(kind="LLMClient", name="x", accountNumber="9999-9999-9999"),
        ):
            with self.subTest(resource=resource.model_dump(exclude_none=True)):
                with self.assertRaises(SAMBudgetBrokerError):
                    broker.resolve_locator(resource)

    def test_resolve_account_needs_an_account(self):
        broker = self.broker_for(self.manifest_text())
        self.assertEqual(broker.resolve_account(None), broker.account)
        with patch.object(SAMBudgetBroker, "account", new_callable=PropertyMock, return_value=None):
            with self.assertRaises(SAMBudgetBrokerError):
                broker.resolve_account(None)

    def test_without_a_budget_manifest_or_user_profile(self):
        """Without a budget there is no manifest to describe, and a wrong manifest or a missing profile is an error."""
        broker = self.broker_for(self.manifest_text())
        request = required(broker.request, "broker.request")
        with patch.object(SAMBudgetBroker, "budget", new_callable=PropertyMock, return_value=None):
            self.assertIsNone(broker.django_orm_to_manifest_dict())
        broker._manifest = {"kind": "Wrong"}  # type: ignore[assignment]  # pylint: disable=protected-access
        with self.assertRaises(SAMBudgetBrokerError):
            _ = broker.manifest
        broker._manifest = None  # pylint: disable=protected-access
        with patch.object(SAMBudgetBroker, "user_profile", new_callable=PropertyMock, return_value=None):
            with self.assertRaises(SAMBrokerNotReadyError):
                broker.get(request)

    def test_not_implemented_commands_and_logs(self):
        broker = self.broker_for(self.manifest_text())
        request = required(broker.request, "broker.request")
        for command in (broker.prompt, broker.deploy, broker.undeploy):
            with self.subTest(command=command.__name__):
                with self.assertRaises(SAMBrokerNotImplementedError):
                    command(request)
        self.assertEqual(broker.logs(request).status_code, 200)

    def test_command_guards(self):
        """``apply()`` needs a manifest, ``describe()`` needs a name, and ``delete()`` needs an existing budget."""
        broker = self.broker_for(self.manifest_text())
        request = required(broker.request, "broker.request")
        with patch.object(SAMBudgetBroker, "manifest", new_callable=PropertyMock, return_value=None):
            with self.assertRaises(SAMBrokerNotReadyError):
                broker.apply(request)
            with self.assertRaises(SAMBrokerNotReadyError):
                broker.manifest_to_django_orm()
        with patch.object(SAMBudgetBroker, "name", new_callable=PropertyMock, return_value=None):
            with self.assertRaises(SAMBrokerNotReadyError):
                broker.describe(request)
        with patch.object(SAMBudgetBroker, "budget", new_callable=PropertyMock, return_value=None):
            with self.assertRaises(SAMBrokerNotFoundError):
                broker.delete(request)

    def test_describe_and_delete_failures(self):
        self.broker.apply(self.request, **self.kwargs)
        broker = self.broker_for(self.manifest_text())
        request = required(broker.request, "broker.request")
        with patch.object(SAMBudgetBroker, "django_orm_to_manifest_dict", side_effect=RuntimeError("bad")):
            with self.assertRaises(SAMBudgetBrokerError):
                broker.describe(request, **self.kwargs)
        with (
            patch.object(SAMBudgetBroker, "verify_no_dependencies"),
            patch.object(Budget, "delete", side_effect=RuntimeError("database down")),
        ):
            with self.assertRaises(SAMBudgetBrokerError):
                broker.delete(request, **self.kwargs)
        with patch.object(SAMBudgetBroker, "is_superuser", new_callable=PropertyMock, return_value=False):
            with patch.object(SAMBudgetBroker, "is_visible_budget", return_value=True):
                with self.assertRaises(SAMBudgetBrokerError):
                    broker.delete(request, **self.kwargs)
