"""
Test the web console's diagrams of a resource: :mod:`smarter.apps.backoffice.dashboard.diagrams`.

No LLM provider is called: the guardrails that use a model have a fake one. No charge is queued.
"""

import io
from datetime import timedelta
from decimal import Decimal
from http import HTTPStatus
from typing import get_args
from unittest.mock import patch

from django.core.management import call_command
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from openai.types.completion_usage import CompletionUsage

from smarter.apps.backoffice.dashboard.diagrams import (
    change_reach as change_reach_module,
)
from smarter.apps.backoffice.dashboard.diagrams.budget_checks import forecast
from smarter.apps.backoffice.dashboard.diagrams.contract import (
    MAX_TRIED_TEXT,
    SCHEMA_PATH,
    GuardrailActionValue,
    contract_schema,
    contract_schema_json,
)
from smarter.apps.backoffice.dashboard.views.views.api.urls import (
    DashboardApiReverseNames,
)
from smarter.apps.backoffice.guardrail.models import (
    Guardrail,
    GuardrailAction,
    GuardrailEvent,
)
from smarter.apps.backoffice.guardrail.services import GuardrailPipeline
from smarter.apps.backoffice.guardrail.tests.base_classes import (
    FakeGuardrailClient,
    GuardrailTestBase,
    fake_client,
    input_messages,
)
from smarter.apps.backoffice.llmtool.models import PluginMeta
from smarter.apps.backoffice.provider.models import Provider
from smarter.apps.backoffice.provider.services.text_completion.lib.budgets import (
    prompt_budget_resources,
)
from smarter.apps.backoffice.proxy.models import Proxy, ProxyGuardrails
from smarter.apps.core.account.models import (
    Account,
    Budget,
    Charge,
    ChargeTypes,
    User,
    UserProfile,
)
from smarter.apps.core.account.models.budget import get_resource_lock_message
from smarter.apps.core.account.tests.base_classes import TestAccountQueuedTasksMixin
from smarter.apps.core.account.tests.factories import (
    factory_account_teardown,
    mortal_user_factory,
)
from smarter.apps.core.secret.models import Secret
from smarter.apps.core.secret.tests.factories import secret_factory
from smarter.apps.frontoffice.llmclient.models import LLMClient, LLMClientGuardrails
from smarter.apps.frontoffice.llmclient.models import LLMClientPlugin as PluginLink
from smarter.lib import json
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.openai.messages import content_text
from smarter.lib.typing import SmarterDictType
from smarter.lib.unittest.base_classes import SmarterTestBase

CHARGE_PATCH = "smarter.apps.backoffice.dashboard.diagrams.prompt_path.charge_guardrail_usage"


class DiagramTestBase(GuardrailTestBase, TestAccountQueuedTasksMixin):
    """
    An LLMClient and a Proxy, whose Provider has a Secret, are the admin user's.

    ``admin_user`` is a superuser. ``non_admin_user`` is in the same account, and ``stranger`` in another.
    """

    secret: Secret
    provider: Provider
    llmclient: LLMClient
    proxy: Proxy
    stranger: User
    stranger_account: Account
    stranger_profile: UserProfile

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.stranger, cls.stranger_account, cls.stranger_profile = mortal_user_factory()
        name = f"test_diagram_{cls.hash_suffix}"
        cls.secret = secret_factory(
            user_profile=cls.user_profile, name=name, description="A fake api key.", value="sk-test-0123456789"
        )
        cls.provider = Provider.objects.create(
            sharing="shared",
            user_profile=cls.user_profile,
            name=name,
            description="A fake provider.",
            base_url="https://api.example-llm.com/v1/",
            api_key=cls.secret,
            default_model="example-model",
            is_active=True,
        )
        cls.llmclient = LLMClient.objects.create(
            sharing="shared",
            name=name,
            user_profile=cls.user_profile,
            provider=name,
            default_model=None,
            deployed=False,
        )
        cls.proxy = Proxy.objects.create(
            sharing="shared", name=name, user_profile=cls.user_profile, provider=cls.provider
        )

    @classmethod
    def tearDownClass(cls):
        cls.proxy.delete()
        cls.llmclient.delete()
        cls.provider.delete()
        cls.secret.delete()
        factory_account_teardown(cls.stranger, cls.stranger_account, cls.stranger_profile)
        super().tearDownClass()

    def use(self, *guardrails: Guardrail) -> None:
        """Give the LLMClient and the Proxy guardrails, until the test ends."""
        for guardrail in guardrails:
            llmclient_link = LLMClientGuardrails.objects.create(llmclient=self.llmclient, guardrail=guardrail)
            self.addCleanup(LLMClientGuardrails.objects.filter(pk=llmclient_link.pk).delete)
            proxy_link = ProxyGuardrails.objects.create(proxy=self.proxy, guardrail=guardrail)
            self.addCleanup(ProxyGuardrails.objects.filter(pk=proxy_link.pk).delete)

    def client_of(self, user: User | None = None) -> Client:
        """A signed-in client, of the superuser by default."""
        client = Client()
        client.force_login(user or self.admin_user)
        return client

    def url(self, diagram: str, record_locator: str) -> str:
        """The url of a diagram of a resource."""
        return reverse(f"{DashboardApiReverseNames.namespace}:{diagram}", args=[record_locator])

    def get(
        self, diagram: str, resource, user: User | None = None, status: int = HTTPStatus.OK, **params
    ) -> SmarterDictType:
        """Get a diagram, and return the response's JSON."""
        response = self.client_of(user).get(self.url(diagram, resource.record_locator), params)
        self.assertEqual(response.status_code, status, response.content[:300])
        return json.loads(response.content)

    def post(self, resource, body: SmarterDictType, user: User | None = None, status: int = HTTPStatus.OK):
        """Try a text, and return the response's JSON."""
        url = self.url(DashboardApiReverseNames.prompt_path, resource.record_locator)
        response = self.client_of(user).post(url, data=json.dumps(body), content_type="application/json")
        self.assertEqual(response.status_code, status, response.content[:300])
        return json.loads(response.content)


class TestContract(SmarterTestBase):
    """Test the contract's schema, and that its committed copy is current."""

    def test_schema_is_current(self):
        """The committed schema is the models' schema."""
        self.assertEqual(
            SCHEMA_PATH.read_text(encoding="utf-8"),
            contract_schema_json(),
            "resource-diagrams.schema.json is out of date. Run `make resource-diagrams-contract`, and commit it.",
        )

    def test_every_field_is_required(self):
        """A response always has every field, so the TypeScript types have no optional ones."""
        for name, definition in contract_schema()["$defs"].items():
            with self.subTest(name=name):
                self.assertEqual(set(definition.get("required", [])), set(definition["properties"]))

    def test_actions(self):
        """The contract knows every action of a guardrail."""
        self.assertEqual(set(get_args(GuardrailActionValue)), set(GuardrailAction.values))

    def test_export_command(self):
        """The export command writes the schema."""
        output = io.StringIO()
        call_command("export_resource_diagrams_schema", stdout=output)
        self.assertIn("resource-diagrams.schema.json", output.getvalue())


class TestPromptPath(DiagramTestBase):
    """Test what happens to a prompt, and trying a text."""

    def path(self, resource=None, user: User | None = None, status: int = HTTPStatus.OK) -> SmarterDictType:
        """Get the diagram of the LLMClient, or of another resource."""
        return self.get(DashboardApiReverseNames.prompt_path, resource or self.llmclient, user, status)

    def test_without_guardrails(self):
        """A prompt goes straight to the model."""
        path = self.path()
        self.assertEqual((path["kind"], path["name"], path["isOn"]), ("LLMClient", self.llmclient.name, True))
        self.assertEqual((path["input"], path["output"], path["off"]), ([], [], []))
        self.assertEqual(path["model"]["provider"], self.provider.name)
        self.assertEqual(path["model"]["model"], "example-model")

    def test_tools(self):
        """The model's tools are named, but not what the LLMClient has for other reasons."""
        plugin_meta = PluginMeta.objects.create(
            name=f"test_diagram_{self.hash_suffix}", user_profile=self.user_profile, plugin_class="static"
        )
        self.addCleanup(PluginMeta.objects.filter(pk=plugin_meta.pk).delete)
        link = PluginLink.objects.create(llmclient=self.llmclient, plugin_meta=plugin_meta)
        self.addCleanup(PluginLink.objects.filter(pk=link.pk).delete)
        self.use(self.new_guardrail("test_diagram_tools"))
        self.assertEqual(self.path()["model"]["tools"], [plugin_meta.name])

    def test_the_order_and_the_stages(self):
        """The guardrails are in the pipeline's order, on each side that they check."""
        last = self.new_guardrail("test_diagram_last", priority=30)
        both = self.new_guardrail("test_diagram_both", priority=20, stage="both", action="flag")
        first = self.new_guardrail("test_diagram_first", priority=10, fail_closed=True)
        off = self.new_guardrail("test_diagram_off", is_active=False)
        self.use(last, both, first, off)
        for resource in (self.llmclient, self.proxy):
            with self.subTest(resource=resource):
                path = self.path(resource)
                self.assertEqual([check["name"] for check in path["input"]], [first.name, both.name, last.name])
                self.assertEqual([check["name"] for check in path["output"]], [both.name])
                self.assertEqual(path["off"], [off.name])
        check = path["input"][0]
        self.assertTrue(check["blocksOnFailure"])
        self.assertEqual((check["action"], check["priority"]), ("block", 10))
        self.assertEqual(check["message"], first.effective_message)
        self.assertTrue(path["input"][1]["isBoth"])
        self.assertIsNone(path["input"][1]["message"])

    def test_monitor_mode_never_blocks(self):
        """A guardrail in monitor mode blocks neither what it finds, nor when it fails."""
        self.use(self.new_guardrail("test_diagram_monitor", mode="monitor", fail_closed=True))
        check = self.path()["input"][0]
        self.assertTrue(check["isMonitor"])
        self.assertFalse(check["blocksOnFailure"])
        self.assertIsNone(check["message"])
        self.assertEqual(check["action"], "block")

    def test_a_proxy(self):
        """A Proxy's caller names the model, and an inactive Proxy takes no prompts."""
        self.proxy.is_active = False
        self.proxy.save()
        self.addCleanup(Proxy.objects.filter(pk=self.proxy.pk).update, is_active=True)
        path = self.path(self.proxy)
        self.assertFalse(path["isOn"])
        self.assertIsNone(path["model"]["model"])
        self.assertEqual(path["model"]["provider"], self.provider.name)

    def test_a_guardrail_that_the_user_may_not_read(self):
        """It has its place in the path, and nothing else."""
        self.use(self.new_guardrail("test_diagram_private", user_profile=self.stranger_profile))
        check = self.path(user=self.non_admin_user)["input"][0]
        self.assertEqual(
            (check["name"], check["action"], check["message"], check["priority"]), (None, None, None, None)
        )
        tried = self.post(self.llmclient, {"stage": "input", "text": "forbidden"}, self.non_admin_user)
        self.assertEqual(tried["checks"], [{"name": None, "outcome": "blocked", "text": None, "reason": None}])

    def test_not_found(self):
        """Another account's LLMClient, a resource of another kind, and no resource at all, are all a 404."""
        self.path(user=self.stranger, status=HTTPStatus.NOT_FOUND)
        self.path(self.secret, status=HTTPStatus.NOT_FOUND)
        self.post(self.llmclient, {"stage": "input", "text": "a"}, self.stranger, HTTPStatus.NOT_FOUND)
        response = self.client_of().get(self.url(DashboardApiReverseNames.prompt_path, "nonsense"))
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)

    def test_trying_a_text(self):
        """Each guardrail sees the text as the ones before it left it, and the one that blocks ends it."""
        redact = self.new_guardrail("test_diagram_1", priority=1, action="redact", replacement="[x]")
        logged = self.new_guardrail("test_diagram_2", priority=2, action="log", config={"keywords": ["hello"]})
        seen = self.new_guardrail("test_diagram_3", priority=3, config={"keywords": ["forbidden"]})
        flag = self.new_guardrail("test_diagram_4", priority=4, action="flag", config={"keywords": ["x"]})
        monitor = self.new_guardrail("test_diagram_5", priority=5, mode="monitor", config={"keywords": ["hello"]})
        block = self.new_guardrail("test_diagram_6", priority=6, config={"keywords": ["hello"]}, message="No hello.")
        never = self.new_guardrail("test_diagram_7", priority=7)
        guardrails = [redact, logged, seen, flag, monitor, block, never]
        self.use(*guardrails)
        tried = self.post(self.llmclient, {"stage": "input", "text": "hello forbidden"})
        outcomes = [check["outcome"] for check in tried["checks"]]
        self.assertEqual(outcomes, ["redacted", "logged", "passed", "flagged", "monitored", "blocked"])
        self.assertEqual(tried["checks"][0]["text"], "hello [x]")
        self.assertIn("hello", tried["checks"][1]["reason"])
        self.assertTrue(tried["isBlocked"])
        self.assertEqual(tried["text"], "No hello.")
        self.assertFalse(GuardrailEvent.objects.filter(guardrail__in=guardrails).exists())

    def test_trying_is_what_the_pipeline_does(self):
        """The text that is left is what the pipeline of all the guardrails leaves of it."""
        first = self.new_guardrail("test_diagram_a", priority=1, action="redact", replacement="hello")
        second = self.new_guardrail(
            "test_diagram_b", priority=2, action="transform", replacement="bye", config={"keywords": ["hello"]}
        )
        self.use(first, second)
        tried = self.post(self.proxy, {"stage": "input", "text": "a forbidden word"})
        result = GuardrailPipeline([second, first], record_events=False).run_pre(input_messages("a forbidden word"))
        latest = result.messages()[-1]
        self.assertEqual(tried["text"], content_text(latest.get(OpenAIMessageKeys.MESSAGE_CONTENT_KEY)))
        self.assertEqual(tried["text"], "a bye word")
        self.assertFalse(tried["isBlocked"])

    def test_trying_a_reply(self):
        """A reply is checked by the output guardrails."""
        self.use(
            self.new_guardrail("test_diagram_in", stage="input"),
            self.new_guardrail("test_diagram_out", stage="output", action="redact", replacement="***"),
        )
        tried = self.post(self.llmclient, {"stage": "output", "text": "a forbidden word"})
        self.assertEqual([check["name"] for check in tried["checks"]], ["test_diagram_out"])
        self.assertEqual(tried["text"], "a *** word")

    def test_a_check_that_fails(self):
        """A check that can't run lets the text through, unless it blocks on failure."""
        judge = {"strategy": "llm_judge", "config": {"judgePrompt": "Is it bad? {text}"}}
        self.use(
            self.new_guardrail("test_diagram_open", priority=1, **judge),
            self.new_guardrail("test_diagram_closed", priority=2, fail_closed=True, **judge),
        )
        with fake_client(FakeGuardrailClient(fail=True)), patch(CHARGE_PATCH):
            tried = self.post(self.llmclient, {"stage": "input", "text": "hello"})
        self.assertEqual([check["outcome"] for check in tried["checks"]], ["failed", "failed_blocked"])
        self.assertTrue(tried["isBlocked"])

    def test_a_model_call_is_charged_to_the_user(self):
        """A guardrail's call to a model is charged to the user who tries the text."""
        guardrail = self.new_guardrail(
            "test_diagram_judge", strategy="llm_judge", config={"judgePrompt": "Is it bad? {text}"}
        )
        self.use(guardrail)
        self.assertTrue(self.path()["input"][0]["callsModel"])
        usage = CompletionUsage(prompt_tokens=10, completion_tokens=2, total_tokens=12)
        with fake_client(FakeGuardrailClient(usage=usage)), patch(CHARGE_PATCH) as charge:
            self.post(self.llmclient, {"stage": "input", "text": "hello"}, self.non_admin_user)
        meter, user_profile, locator = charge.call_args.args
        self.assertEqual([call.total_tokens for call in meter], [12])
        self.assertEqual(user_profile, self.non_admin_user_profile)
        self.assertEqual(locator, self.llmclient.record_locator)

    def test_a_budget_forbids_a_model_call(self):
        """A text isn't tried on a model when a budget forbids the user more charges."""
        target = "smarter.apps.core.account.models.budget.get_resource_lock_message"
        self.use(self.new_guardrail("test_diagram_free"))
        with patch(target, return_value="Your allowance is spent."):
            self.post(self.llmclient, {"stage": "input", "text": "hello"})
            judge = self.new_guardrail(
                "test_diagram_paid", strategy="llm_judge", config={"judgePrompt": "Is it bad? {text}"}
            )
            self.use(judge)
            with fake_client() as client:
                body = {"stage": "input", "text": "hello"}
                answer = self.post(self.llmclient, body, status=HTTPStatus.PAYMENT_REQUIRED)
        self.assertEqual(answer["error"], "Your allowance is spent.")
        self.assertEqual(client.calls, [])

    def test_a_text_that_is_refused(self):
        """An empty text, one that is too long, and an unknown stage, are refused."""
        for body in (
            {"stage": "input", "text": ""},
            {"stage": "input", "text": "a" * (MAX_TRIED_TEXT + 1)},
            {"stage": "both", "text": "a"},
        ):
            with self.subTest(stage=body["stage"], length=len(body["text"])):
                answer = self.post(self.llmclient, body, status=HTTPStatus.BAD_REQUEST)
                self.assertIn(str(MAX_TRIED_TEXT), answer["error"])


class TestBudgetChecks(DiagramTestBase):
    """Test which budget stops a prompt first."""

    def budgets(self, resource=None, user: User | None = None, **params) -> SmarterDictType:
        """Get the diagram of the LLMClient, or of another resource."""
        return self.get(DashboardApiReverseNames.budget_checks, resource or self.llmclient, user, **params)

    def budget(self, resource, spent: str = "0", **fields) -> Budget:
        """Attach a budget to a resource that has spent something since the budget was attached, ten days ago."""
        name = f"test_diagram_{self.hash_suffix}_{Budget.objects.count()}"
        values = {"absolute_limit": Decimal("10.00"), "message": "It is spent.", **fields}
        budget = Budget.objects.create(name=name, **values)
        locator = resource.record_locator
        self.addCleanup(get_resource_lock_message.invalidate, locator)
        self.addCleanup(Budget.objects.filter(pk=budget.pk).delete)
        budget.attach(resource, start_date=timezone.now() - timedelta(days=10))
        if Decimal(spent):
            charge = Charge.objects.create(
                resource_locator=locator,
                charge_type=ChargeTypes.PROMPT_COMPLETION.value,
                prompt_tokens=0,
                completion_tokens=0,
                total_tokens=0,
                total_cost=Decimal(spent),
            )
            self.addCleanup(Charge.objects.filter(pk=charge.pk).delete)
        get_resource_lock_message.invalidate(locator)
        return budget

    def roles(self, diagram: SmarterDictType) -> list[str]:
        """What a prompt is checked against."""
        return [check[OpenAIMessageKeys.MESSAGE_ROLE_KEY] for check in diagram["checks"]]

    def test_without_budgets(self):
        """Nothing stops a prompt."""
        diagram = self.budgets()
        self.assertEqual(self.roles(diagram), ["provider", "llmclient", "user", "account"])
        self.assertFalse(diagram["isStopped"])
        self.assertIsNone(diagram["first"])
        self.assertEqual((diagram["payer"], diagram["hasOtherPayer"]), ("you", False))

    def test_the_checks_are_the_prompts_own(self):
        """The LLMClient's checks are in the order in which the prompt itself is checked."""
        resources = prompt_budget_resources(self.provider, self.llmclient, self.user_profile)
        self.assertEqual(resources, [self.provider, self.llmclient, self.user_profile, self.account])
        names = [check["name"] for check in self.budgets()["checks"]]
        person = self.admin_user.get_full_name()
        self.assertEqual(names, [self.provider.name, self.llmclient.name, person, self.account.company_name])

    def test_a_proxy(self):
        """A Proxy's caller pays, and the key of the request may have a budget too."""
        diagram = self.budgets(self.proxy, self.non_admin_user)
        self.assertEqual(self.roles(diagram), ["proxy", "provider", "user", "account", "api_key"])
        self.assertFalse(diagram["hasOtherPayer"])

    def test_the_owner_pays(self):
        """Once an LLMClient is deployed, its owner pays, rather than the person who prompts."""
        mine = self.budgets(user=self.non_admin_user)
        self.assertTrue(mine["hasOtherPayer"])
        theirs = self.budgets(user=self.non_admin_user, payer="owner")
        self.assertEqual(theirs["payer"], "owner")
        self.assertEqual(self.roles(theirs)[-1], "api_key")
        self.assertIn(self.admin_user.last_name, theirs["checks"][2]["name"])
        self.assertIn(self.non_admin_user.last_name, mine["checks"][2]["name"])

    def test_which_is_first(self):
        """The budget that is spent soonest at its pace stops prompts first.

        One that only warns stops nothing.
        """
        self.budget(self.llmclient, spent="4.00")
        self.budget(self.account, spent="8.00")
        self.budget(self.user_profile, spent="9.90", action="warn")
        diagram = self.budgets()
        self.assertEqual(diagram["first"], {"check": 3, "gauge": 0})
        self.assertFalse(diagram["isStopped"])
        gauge = diagram["checks"][3]["gauges"][0]
        self.assertEqual((gauge["percent"], gauge["limit"], gauge["actual"]), (80.0, 10.0, 8.0))
        self.assertIsNone(gauge["period"])
        self.assertIsNone(gauge["renewsAt"])
        self.assertEqual(gauge["message"], "It is spent.")
        warning = diagram["checks"][2]["gauges"][0]
        self.assertTrue(warning["isWarnOnly"])
        self.assertIsNone(warning["stopsAt"])

    def test_stopped(self):
        """A budget that is spent stops prompts now, with its message."""
        self.budget(self.llmclient, spent="12.00", periodic_limit=Decimal("100.00"))
        diagram = self.budgets()
        self.assertTrue(diagram["isStopped"])
        self.assertEqual(diagram["checks"][1]["stoppedMessage"], "It is spent.")
        self.assertEqual(diagram["first"], {"check": 1, "gauge": 1})
        self.assertEqual(diagram["checks"][1]["gauges"][0]["period"], "month")

    def test_budgets_that_the_user_may_not_see(self):
        """They aren't shown, but the diagram still says that prompts are stopped, as the user would be told."""
        self.budget(self.llmclient, spent="12.00")
        diagram = self.budgets(user=self.non_admin_user)
        check = diagram["checks"][1]
        self.assertTrue(check["isHidden"])
        self.assertEqual(check["gauges"], [])
        self.assertEqual(check["stoppedMessage"], "It is spent.")
        self.assertTrue(diagram["isStopped"])
        self.assertEqual(diagram["first"], {"check": 1, "gauge": None})

    def test_tools(self):
        """A tool's budget stops the tool, so it is apart from those of the prompt."""
        plugin_meta = PluginMeta.objects.create(
            name=f"test_diagram_budget_{self.hash_suffix}", user_profile=self.user_profile, plugin_class="static"
        )
        self.addCleanup(PluginMeta.objects.filter(pk=plugin_meta.pk).delete)
        link = PluginLink.objects.create(llmclient=self.llmclient, plugin_meta=plugin_meta)
        self.addCleanup(PluginLink.objects.filter(pk=link.pk).delete)
        self.assertEqual(self.budgets()["tools"], [])
        self.budget(plugin_meta, spent="12.00")
        diagram = self.budgets()
        self.assertEqual([tool["name"] for tool in diagram["tools"]], [plugin_meta.name])
        self.assertEqual(diagram["tools"][0][OpenAIMessageKeys.MESSAGE_ROLE_KEY], "tool")
        self.assertFalse(diagram["isStopped"])

    def test_a_budget_that_has_ended(self):
        """A budget whose duration has ended has no gauge."""
        self.budget(self.llmclient, spent="1.00", period="day", duration=2)
        self.assertEqual(self.budgets()["checks"][1]["gauges"], [])

    def test_forecast(self):
        """Spending reaches a limit when it goes on as it did."""
        now = timezone.now()
        since = now - timedelta(days=10)
        day = timedelta(days=1)
        at = forecast(Decimal("10"), Decimal("5"), since, now, day)
        self.assertEqual(at, now + timedelta(days=10))
        self.assertEqual(forecast(Decimal("10"), Decimal("10"), since, now, day), now)
        self.assertIsNone(forecast(Decimal("10"), Decimal("0"), since, now, day))
        self.assertIsNone(forecast(Decimal("10"), Decimal("5"), now - timedelta(hours=1), now, day))
        self.assertIsNone(forecast(Decimal("10000"), Decimal("1"), since, now, day))

    def test_not_found(self):
        """Another account's LLMClient, and a resource of another kind, are a 404."""
        for resource, user in ((self.llmclient, self.stranger), (self.secret, None)):
            self.get(DashboardApiReverseNames.budget_checks, resource, user, HTTPStatus.NOT_FOUND)


class TestChangeReach(DiagramTestBase):
    """Test what a change reaches: the Secret's Provider, its Proxy and Guardrail, and the LLMClients of both."""

    other_llmclient: LLMClient
    guardrail: Guardrail

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # its judge uses the Provider, which a Guardrail names in its config.
        cls.guardrail = cls.create_guardrail(
            "test_diagram_reach",
            strategy="llm_judge",
            config={"judgePrompt": "Is it bad? {text}", "provider": cls.provider.name},
        )
        cls.other_llmclient = LLMClient.objects.create(
            name=f"test_diagram_other_{cls.hash_suffix}",
            user_profile=cls.stranger_profile,
            provider="openai",
            deployed=True,
        )
        LLMClientGuardrails.objects.create(llmclient=cls.other_llmclient, guardrail=cls.guardrail)
        LLMClientGuardrails.objects.create(llmclient=cls.llmclient, guardrail=cls.guardrail)

    @classmethod
    def tearDownClass(cls):
        LLMClientGuardrails.objects.filter(guardrail=cls.guardrail).delete()
        cls.other_llmclient.delete()
        super().tearDownClass()

    def reach(self, resource, user: User | None = None, status: int = HTTPStatus.OK) -> SmarterDictType:
        """Get the diagram of a resource."""
        return self.get(DashboardApiReverseNames.change_reach, resource, user, status)

    def names(self, level: SmarterDictType) -> set[str | None]:
        """The names of the resources of a step."""
        return {resource["node"]["name"] for resource in level["resources"]}

    def test_the_whole_chain(self):
        """It follows each resource to the next, each once, at the fewest steps."""
        reach = self.reach(self.secret)
        self.assertEqual((reach["kind"], reach["name"], reach["isLive"]), ("Secret", self.secret.name, None))
        kinds = [[resource["node"]["kind"] for resource in level["resources"]] for level in reach["levels"]]
        self.assertEqual(kinds, [["Provider"], ["Proxy", "Guardrail", "LLMClient"], ["LLMClient"]])
        self.assertEqual(self.names(reach["levels"][2]), {self.other_llmclient.name})
        self.assertEqual((reach["total"], reach["accounts"], reach["live"]), (5, 2, 2))
        self.assertFalse(reach["isPartial"])

    def test_what_it_is_used_through(self):
        """Each resource says what it uses on the way to the one that is changed."""
        levels = self.reach(self.secret)["levels"]
        self.assertEqual(levels[0]["resources"][0]["usedThrough"], [self.secret.record_locator])
        self.assertEqual(levels[2]["resources"][0]["usedThrough"], [self.guardrail.record_locator])

    def test_another_account(self):
        """A superuser learns whose the resources of another account are."""
        other = self.reach(self.guardrail)["levels"][0]["resources"][0]
        self.assertEqual(other["node"]["name"], self.other_llmclient.name)
        self.assertTrue(other["isOtherAccount"])
        self.assertTrue(other["isLive"])
        self.assertEqual(other["account"], self.stranger_account.company_name)

    def test_what_the_user_may_not_read(self):
        """It is counted, but neither it nor its account is named."""
        reach = self.reach(self.guardrail, self.non_admin_user)
        hidden = [r for r in reach["levels"][0]["resources"] if not r["node"]["readable"]]
        self.assertEqual(len(hidden), 1)
        self.assertEqual((hidden[0]["node"]["name"], hidden[0]["node"]["owner"], hidden[0]["account"]), (None,) * 3)
        self.assertTrue(hidden[0]["isOtherAccount"])
        self.assertEqual(reach["total"], 2)

    def test_nothing_uses_it(self):
        """A resource that nothing uses has no steps, but people may use it themselves."""
        reach = self.reach(self.proxy)
        self.assertEqual((reach["levels"], reach["total"], reach["isLive"]), ([], 0, True))

    def test_limits(self):
        """It draws only some resources of a step, and looks for only so many."""
        with patch.object(change_reach_module, "MAX_DRAWN", 1):
            level = self.reach(self.secret)["levels"][1]
            self.assertEqual((len(level["resources"]), level["more"]), (1, 2))
        with patch.object(change_reach_module, "MAX_REACHED", 2):
            reach = self.reach(self.secret)
            self.assertTrue(reach["isPartial"])
            self.assertEqual(reach["total"], 2)

    def test_not_found(self):
        """A resource that the user may not read is a 404."""
        self.reach(self.secret, self.stranger, HTTPStatus.NOT_FOUND)
