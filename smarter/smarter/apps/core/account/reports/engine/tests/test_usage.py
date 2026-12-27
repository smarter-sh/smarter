"""
Test :mod:`smarter.apps.core.account.reports.engine.usage`: the usage reports, histories and summaries of every kind of resource.

The prompts of May 2033, of the test LLMClient (:class:`~smarter.apps.core.account.reports.engine.tests.base_classes.ResourceReportsTestBase`):

1. day 1, the superuser: one call, a Guardrail's check through the judge's Provider, and calls of the plugin and the
   MCPClient;
2. day 2, the account's administrator, with the API key: two calls, and a call of the Extension;
3. day 3, the non-admin: failed (500) before any call;
4. day 4, the administrator, with the API key: a cli ``apply``, without calls (day 2's prompt, sent with the cli,
   also left the cli's own ``Prompt`` and ``ChatConfig`` entries, which name the LLMClient but aren't its requests);
5. day 10, a user of another account: one call;
6. day 11, the superuser, while the journal was off: one call, with no entry and no journal key;
7. day 12, the non-admin: one call and a call of the MCPClient, then failed (502).
"""

from datetime import date
from typing import Optional

from django.db.models import Model

from smarter.apps.backoffice.llmtool.reports.usage import (
    EXTENSION_REPORTS,
    PLUGIN_REPORTS,
)
from smarter.apps.backoffice.mcpclient.models import MCPClient
from smarter.apps.backoffice.mcpclient.reports.usage import MCPCLIENT_REPORTS
from smarter.apps.backoffice.vectorsearch.models import Vectorsearch
from smarter.apps.backoffice.vectorsearch.reports.usage import VECTORSEARCH_REPORTS
from smarter.apps.backoffice.vectorstore.reports.usage import VECTORSTORE_REPORTS
from smarter.apps.core.account.models import Charge, ChargeTypes, UserProfile
from smarter.apps.core.account.reports.charges import call_sibling_locator
from smarter.apps.core.account.reports.engine.usage import (
    CALL_FIELDS,
    TOTALS_FIELDS,
    UNATTRIBUTED_USERNAME,
    ResourceReportKind,
    build_history_page,
    build_summary,
    build_usage_report,
)
from smarter.apps.core.customdomain.reports.usage import CUSTOM_DOMAIN_REPORTS
from smarter.apps.core.drf.reports.usage import API_KEY_REPORTS
from smarter.apps.core.journal.context import new_journal_key
from smarter.apps.core.journal.models import SAMJournal
from smarter.apps.frontoffice.llmclient.reports.usage import LLMCLIENT_REPORTS
from smarter.lib.reports.contract import NO_API_KEY
from smarter.lib.reports.engine.contract import (
    ResourceHistoryQuery,
    ResourceSummaryQuery,
    ResourceUsageQuery,
    ResourceUsageReport,
    ResourceUsageTotals,
)
from smarter.lib.reports.periods import UsageQueryError
from smarter.lib.reports.remainder import UNATTRIBUTED
from smarter.lib.reports.tests.footing import assert_foots

from .base_classes import END, JUDGE_MODEL, START, Call, ResourceReportsTestBase, at


class ResourceReportsScenario(ResourceReportsTestBase):
    """
    Record the prompts that the module's docstring lists, once per class, and read a resource's report of them.

    The report tests in this module inherit from this class. :meth:`usage` returns a resource's report of May 2033 as a
    given user sees it.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        mcpclient = cls.mcpclient.record_locator
        cls.record_prompt(
            cls.user_profile,
            at(1),
            guardrail_call=Call(30, 5, "0.002", JUDGE_MODEL),
            tools=(cls.plugin.record_locator, mcpclient),
        )
        cls.record_prompt(
            cls.staff_user_profile,
            at(2),
            calls=(Call(200, 40), Call(50, 10)),
            api_key=cls.api_key,
            tools=(cls.extension.record_locator,),
        )
        cls.record_prompt(cls.non_admin_user_profile, at(3), calls=(), status=500)
        cls.record_prompt(cls.staff_user_profile, at(4), calls=(), api_key=cls.api_key, command="apply")
        # day 2's prompt was sent with the cli: its own entries name the LLMClient too, but aren't its requests.
        cls.record_prompt(cls.staff_user_profile, at(2), calls=(), api_key=cls.api_key, thing="Prompt")
        cls.record_prompt(cls.staff_user_profile, at(2), calls=(), api_key=cls.api_key, thing="ChatConfig")
        cls.record_prompt(cls.other_user_profile, at(10), calls=(Call(400, 80, "0.05"),))
        cls.record_prompt(cls.user_profile, at(11), calls=(Call(1000, 0, "0.1"),), journaled=False)
        cls.record_prompt(
            cls.non_admin_user_profile, at(12), calls=(Call(10, 2, "0.001"),), tools=(mcpclient,), status=502
        )

    def usage(
        self, kind: ResourceReportKind, resource: Model, user_profile: Optional[UserProfile] = None, **query
    ) -> ResourceUsageReport:
        """Return a resource's report of May 2033 as a user sees it, by month unless the query says otherwise."""
        fields = {"start": START, "end": END, "granularity": "month", **query}
        retval = build_usage_report(
            kind, resource, user_profile or self.user_profile, ResourceUsageQuery.model_validate(fields)
        )
        return retval


class TestLLMClientUsageReport(ResourceReportsScenario):
    """
    Test the usage report of an LLMClient: its scopes, filters, periods and breakdowns.

    Every breakdown must add up to the report's totals. The call that was made while the journal was off has no user,
    key or provider to report, so it appears as each breakdown's unattributed row.
    """

    def test_a_superusers_whole_report(self):
        """A superuser's report counts every request and every call, including the unjournaled one."""
        report = self.usage(LLMCLIENT_REPORTS, self.llmclient)
        self.assertEqual(report.scope, "all")
        self.assertEqual(report.kind, "llmclient")
        self.assertEqual(report.resource_id, str(self.llmclient.pk))
        self.assertEqual(report.resource_name, self.llmclient.name)
        totals = report.totals
        self.assertEqual(totals.requests, 6)
        self.assertEqual(totals.errors, 2)
        self.assertEqual(totals.calls, 7)
        self.assertEqual(totals.total_tokens, 120 + 35 + 240 + 60 + 480 + 1000 + 12)
        self.assertAlmostEqual(totals.cost, 0.183, places=6)
        self.assertEqual(len(report.periods), 1)
        self.assertEqual(report.periods[0].start, START)
        self.assertEqual(report.periods[0].calls, 7)

    def test_daily_periods(self):
        """A month by day has a period per day, with zeros for the days without prompts."""
        report = self.usage(LLMCLIENT_REPORTS, self.llmclient, granularity="day")
        self.assertEqual(len(report.periods), 31)
        by_day = {period.start: period for period in report.periods}
        self.assertEqual(by_day[date(2033, 5, 2)].calls, 2)
        self.assertEqual(by_day[date(2033, 5, 3)].errors, 1)
        self.assertEqual(by_day[date(2033, 5, 11)].requests, 0)
        self.assertEqual(by_day[date(2033, 5, 11)].calls, 1)
        self.assertEqual(by_day[date(2033, 5, 20)].requests, 0)

    def test_users_add_up_to_the_totals(self):
        """The unjournaled call is in the unattributed user's row."""
        report = self.usage(LLMCLIENT_REPORTS, self.llmclient)
        users = {user.username: user for user in report.users}
        self.assertEqual(users[self.admin_user.username].calls, 2)
        self.assertEqual(users[self.staff_user.username].requests, 2)
        self.assertEqual(users[self.non_admin_user.username].errors, 2)
        self.assertEqual(users[self.other_user.username].calls, 1)
        unattributed = users[UNATTRIBUTED_USERNAME]
        self.assertIsNone(unattributed.user_profile_id)
        self.assertEqual(unattributed.calls, 1)
        self.assertEqual(unattributed.total_tokens, 1000)
        self.assertEqual(sum(user.calls for user in report.users), report.totals.calls)
        self.assertEqual(sum(user.requests for user in report.users), report.totals.requests)
        self.assertAlmostEqual(sum(user.cost for user in report.users), report.totals.cost, places=6)
        self.assertEqual(report.users[0].username, UNATTRIBUTED_USERNAME, "the costliest is first")

    def test_breakdowns(self):
        """The report is broken down by key, account, model, provider, source, tool, command and status."""
        report = self.usage(LLMCLIENT_REPORTS, self.llmclient)
        api_keys = {api_key.key_id: api_key for api_key in report.api_keys}
        self.assertEqual(api_keys[str(self.api_key.key_id)].requests, 2)
        self.assertEqual(api_keys[str(self.api_key.key_id)].calls, 2)
        self.assertEqual(api_keys[None].requests, 4)
        self.assertEqual(api_keys[None].name, UNATTRIBUTED)
        accounts = {account.account_id: account for account in report.accounts}
        self.assertEqual(accounts[self.account.pk].requests, 5)
        self.assertEqual(accounts[self.other_account.pk].calls, 1)  # type: ignore[attr-defined]
        models = {model.model: model for model in report.models}
        self.assertEqual(models[JUDGE_MODEL].calls, 1)
        self.assertEqual(models["gpt-6-luna"].calls, 6)
        providers = {provider.name: provider for provider in report.providers}
        self.assertEqual(providers[self.provider.name].calls, 5, "the unjournaled call names no provider")
        self.assertEqual(providers[self.judge_provider.name].calls, 1)
        self.assertEqual(providers[self.provider.name].kind, "provider")
        sources = {(source.kind, source.name): source for source in report.sources}
        self.assertEqual(sources[("llmclient", self.llmclient.name)].calls, 6)
        self.assertEqual(sources[("guardrail", self.guardrail.name)].calls, 1)
        tools = {(tool.kind, tool.id): tool for tool in report.tools}
        self.assertEqual(tools[("mcpclient", self.mcpclient.pk)].calls, 2)
        self.assertEqual(tools[("pluginmeta", self.plugin.pk)].calls, 1)
        self.assertEqual(tools[("extension", self.extension.pk)].name, "Test Reports")
        commands = {(command.thing, command.command): command for command in report.commands}
        self.assertEqual(commands[("LLMClient", "prompt")].requests, 5)
        self.assertEqual(commands[("LLMClient", "prompt")].errors, 2)
        self.assertEqual(commands[("LLMClient", "apply")].requests, 1)
        statuses = {status.status: status.requests for status in report.statuses}
        self.assertEqual(statuses, {500: 1, 502: 1})

    def test_an_account_administrator_sees_their_account(self):
        report = self.usage(LLMCLIENT_REPORTS, self.llmclient, self.staff_user_profile)
        self.assertEqual(report.scope, "account")
        self.assertEqual(report.totals.requests, 5)
        self.assertEqual(report.totals.calls, 5)
        usernames = {user.username for user in report.users}
        self.assertNotIn(self.other_user.username, usernames)
        self.assertNotIn(UNATTRIBUTED_USERNAME, usernames)

    def test_a_user_sees_their_own_prompts(self):
        report = self.usage(LLMCLIENT_REPORTS, self.llmclient, self.non_admin_user_profile)
        self.assertEqual(report.scope, "own")
        self.assertEqual(report.totals.requests, 2)
        self.assertEqual(report.totals.errors, 2)
        self.assertEqual(report.totals.calls, 1)
        self.assertEqual([user.username for user in report.users], [self.non_admin_user.username])

    def test_filters(self):
        """A filtered report counts the kept charges only."""
        by_key = self.usage(LLMCLIENT_REPORTS, self.llmclient, api_key=str(self.api_key.key_id))
        self.assertEqual(by_key.totals.requests, 2)
        self.assertEqual(by_key.totals.calls, 2)
        self.assertEqual(len(by_key.api_keys), 2, "the keys aren't filtered by the key")
        without_key = self.usage(LLMCLIENT_REPORTS, self.llmclient, api_key=NO_API_KEY)
        self.assertEqual(without_key.totals.requests, 4)
        self.assertEqual(without_key.totals.calls, 5)
        by_user = self.usage(LLMCLIENT_REPORTS, self.llmclient, user=self.non_admin_user_profile.pk)
        self.assertEqual(by_user.totals.requests, 2)
        self.assertEqual(by_user.totals.calls, 1)
        nobody = self.usage(LLMCLIENT_REPORTS, self.llmclient, user=0)
        self.assertEqual(nobody.totals.requests, 0)

    def assert_breakdowns_foot(self, report: ResourceUsageReport) -> None:
        """
        Assert that each breakdown that the report's filters don't narrow adds up to its totals.

        :param report: The report.
        """
        if report.user is None and "users" in report.breakdowns:
            assert_foots(self, report.users, report.totals, TOTALS_FIELDS, "users")
        if report.api_key is None and "apiKeys" in report.breakdowns:
            assert_foots(self, report.api_keys, report.totals, TOTALS_FIELDS, "api_keys")
        if "accounts" in report.breakdowns:
            assert_foots(self, report.accounts, report.totals, TOTALS_FIELDS, "accounts")
        for name in ("models", "providers", "sources"):
            if name in report.breakdowns:
                assert_foots(self, getattr(report, name), report.totals, CALL_FIELDS, name)

    def test_every_breakdown_foots(self):
        """Every scope, filter and kind: the unjournaled call is each breakdown's unattributed row."""
        reports = [
            self.usage(LLMCLIENT_REPORTS, self.llmclient),
            self.usage(LLMCLIENT_REPORTS, self.llmclient, self.staff_user_profile),
            self.usage(LLMCLIENT_REPORTS, self.llmclient, self.non_admin_user_profile),
            self.usage(LLMCLIENT_REPORTS, self.llmclient, api_key=str(self.api_key.key_id)),
            self.usage(LLMCLIENT_REPORTS, self.llmclient, api_key=NO_API_KEY),
            self.usage(LLMCLIENT_REPORTS, self.llmclient, user=self.non_admin_user_profile.pk),
            self.usage(API_KEY_REPORTS, self.api_key),
            self.usage(CUSTOM_DOMAIN_REPORTS, self.custom_domain),
            self.usage(MCPCLIENT_REPORTS, self.mcpclient),
            self.usage(PLUGIN_REPORTS, self.plugin),
        ]
        for report in reports:
            with self.subTest(kind=report.kind, scope=report.scope, user=report.user, api_key=report.api_key):
                self.assert_breakdowns_foot(report)

    def test_the_unattributed_rows(self):
        """The superuser's unjournaled call names no key, account or provider."""
        report = self.usage(LLMCLIENT_REPORTS, self.llmclient)
        unattributed_key = [api_key for api_key in report.api_keys if api_key.key_id is None]
        self.assertEqual([api_key.name for api_key in unattributed_key], [UNATTRIBUTED])
        self.assertEqual(unattributed_key[0].requests, 4, "the requests without a key")
        self.assertEqual(unattributed_key[0].calls, 5, "and the unjournaled call")
        unattributed_account = [account for account in report.accounts if account.account_id is None]
        self.assertEqual([(account.name, account.calls) for account in unattributed_account], [(UNATTRIBUTED, 1)])
        self.assertEqual(unattributed_account[0].account_number, "")
        unattributed = [row for row in report.providers if row.name == UNATTRIBUTED]
        self.assertEqual([(row.kind, row.id, row.calls, row.requests) for row in unattributed], [("", None, 1, 0)])
        sources = [source.name for source in report.sources]
        self.assertNotIn(UNATTRIBUTED, sources, "an LLMClient's own charge names it, journaled or not")
        self.assertNotIn(UNATTRIBUTED, [model.model for model in report.models], "every charge names its model")

    def test_invalid_queries(self):
        with self.assertRaises(UsageQueryError):
            self.usage(LLMCLIENT_REPORTS, self.llmclient, api_key="not-a-uuid")
        with self.assertRaises(UsageQueryError):
            self.usage(LLMCLIENT_REPORTS, self.llmclient, start=END, end=START)


class TestOtherUsageReports(ResourceReportsScenario):
    """
    Test the usage reports of an API key, a CustomDomain and each kind of tool.

    A resource that only passes usage on reports that of another: a CustomDomain that of its LLMClient, and a
    Vectorstore that of its Vectorsearches. A tool's report counts the prompts that called it. The prompts are those of
    :class:`ResourceReportsScenario`.
    """

    def test_an_api_keys_report(self):
        """The report has the key's requests, including those of the cli, its LLM calls, and what made them."""
        report = self.usage(API_KEY_REPORTS, self.api_key)
        self.assertEqual(report.resource_id, str(self.api_key.key_id))
        self.assertEqual(report.breakdowns, ["models", "providers", "sources", "tools", "commands", "statuses"])
        self.assertEqual(report.totals.requests, 2)
        self.assertEqual(report.totals.calls, 2)
        self.assertEqual(report.totals.total_tokens, 300)
        self.assertEqual(report.users, [])
        commands = {command.command: command.requests for command in report.commands}
        self.assertEqual(commands, {"prompt": 1, "apply": 1})
        self.assertEqual([(source.kind, source.calls) for source in report.sources], [("llmclient", 2)])
        self.assertEqual([(tool.kind, tool.calls) for tool in report.tools], [("extension", 1)])

    def test_a_custom_domains_report(self):
        """A CustomDomain's usage is its LLMClient's."""
        report = self.usage(CUSTOM_DOMAIN_REPORTS, self.custom_domain)
        llmclient_report = self.usage(LLMCLIENT_REPORTS, self.llmclient)
        self.assertEqual(report.totals, llmclient_report.totals)
        self.assertEqual([(source.kind, source.calls) for source in report.sources], [("llmclient", 7)])
        expected = [self.custom_domain.record_locator, self.llmclient.record_locator]
        self.assertEqual(CUSTOM_DOMAIN_REPORTS.locators(self.custom_domain), expected)

    def test_an_mcpclients_report(self):
        """The report has the tool's calls, the prompts that made them, and the LLMClient that sent the prompts."""
        report = self.usage(MCPCLIENT_REPORTS, self.mcpclient)
        self.assertEqual(report.totals.requests, 2)
        self.assertEqual(report.totals.errors, 1)
        self.assertEqual(report.totals.calls, 2)
        self.assertEqual(report.totals.total_tokens, 132)
        self.assertNotIn("tools", report.breakdowns)
        self.assertEqual([(source.name, source.calls) for source in report.sources], [(self.llmclient.name, 2)])
        self.assertEqual([provider.name for provider in report.providers], [self.provider.name])
        self.assertEqual(len(report.users), 2)
        self.assertEqual({status.status for status in report.statuses}, {502})

    def test_a_plugins_and_an_extensions_reports(self):
        plugin_report = self.usage(PLUGIN_REPORTS, self.plugin)
        self.assertEqual(plugin_report.kind, "llmtool")
        self.assertEqual(plugin_report.totals.calls, 1)
        self.assertEqual([user.username for user in plugin_report.users], [self.admin_user.username])
        extension_report = self.usage(EXTENSION_REPORTS, self.extension, self.staff_user_profile)
        self.assertEqual(extension_report.resource_id, self.extension.slug)
        self.assertEqual(extension_report.resource_name, "Test Reports")
        self.assertEqual(extension_report.totals.requests, 1)
        self.assertEqual(extension_report.api_keys[0].key_id, str(self.api_key.key_id))

    def test_a_vectorsearchs_and_a_vectorstores_reports(self):
        """A Vectorstore's calls are those of its Vectorsearches, which are its sources."""
        second = Vectorsearch.objects.create(
            name=f"test_reports_second_{self.hash_suffix}", user_profile=self.user_profile, vectorstore=self.vectorstore
        )
        self.addCleanup(Vectorsearch.objects.filter(pk=second.pk).delete)
        for user_profile, vectorsearch in ((self.staff_user_profile, self.vectorsearch), (self.user_profile, second)):
            prompt = self.record_prompt(user_profile, at(20), calls=(Call(7, 3),), tools=(vectorsearch.record_locator,))
            # the other tests' totals don't count these prompts.
            self.addCleanup(Charge.objects.filter(id__in=prompt.charge_ids).delete)
            self.addCleanup(SAMJournal.objects.filter(key=prompt.key).delete)
        search_report = self.usage(VECTORSEARCH_REPORTS, self.vectorsearch)
        self.assertEqual(search_report.kind, "vectorsearch")
        self.assertEqual((search_report.totals.requests, search_report.totals.calls), (1, 1))
        self.assertEqual([source.name for source in search_report.sources], [self.llmclient.name])
        store_report = self.usage(VECTORSTORE_REPORTS, self.vectorstore)
        self.assertEqual(store_report.kind, "vectorstore")
        self.assertEqual((store_report.totals.requests, store_report.totals.calls), (2, 2))
        names = {source.name for source in store_report.sources}
        self.assertEqual(names, {self.vectorsearch.name, second.name})
        self.assertEqual(store_report.totals.total_tokens, 20)
        own_report = self.usage(VECTORSTORE_REPORTS, self.vectorstore, self.staff_user_profile)
        self.assertEqual(own_report.resource_id, str(self.vectorstore.pk))

    def test_a_tool_that_nobody_called(self):
        mcpclient = MCPClient.objects.create(
            name=f"test_reports_unused_{self.hash_suffix}",
            user_profile=self.user_profile,
            endpoint_url="https://mcp.example.com/mcp",
        )
        self.addCleanup(MCPClient.objects.filter(pk=mcpclient.pk).delete)
        report = self.usage(MCPCLIENT_REPORTS, mcpclient)
        self.assertEqual(report.totals, ResourceUsageTotals())
        self.assertEqual(report.users, [])


class TestHistory(ResourceReportsScenario):
    """
    Test the list of a resource's requests, newest first, one page at a time.

    The list follows the scopes of the report, can be limited to the requests that failed, and continues from a cursor,
    of which an invalid one is refused. A tool's history is the prompts that called it. The prompts are those of
    :class:`ResourceReportsScenario`.
    """

    def page(self, kind: ResourceReportKind, resource: Model, user_profile: Optional[UserProfile] = None, **query):
        """Return a page of a resource's history."""
        query_model = ResourceHistoryQuery.model_validate(query)
        retval = build_history_page(kind, resource, user_profile or self.user_profile, query_model)
        return retval

    def test_pages(self):
        first = self.page(LLMCLIENT_REPORTS, self.llmclient, limit=2)
        self.assertEqual([entry.created_at.day for entry in first.entries], [12, 10])
        self.assertIsNotNone(first.next_cursor)
        second = self.page(LLMCLIENT_REPORTS, self.llmclient, limit=10, before=first.next_cursor)
        self.assertEqual([entry.created_at.day for entry in second.entries], [4, 3, 2, 1])
        self.assertIsNone(second.next_cursor)

    def test_an_entry(self):
        """An entry has the request's caller, key, command, target, model, calls and tokens."""
        page = self.page(LLMCLIENT_REPORTS, self.llmclient, api_key=str(self.api_key.key_id))
        entry = page.entries[1]
        self.assertEqual(entry.created_at.day, 2)
        self.assertEqual(entry.username, self.staff_user.username)
        self.assertEqual(entry.key_name, self.api_key.name)
        self.assertEqual((entry.thing, entry.command, entry.status), ("LLMClient", "prompt", 200))
        self.assertEqual((entry.target_kind, entry.target_name), ("llmclient", self.llmclient.name))
        self.assertEqual((entry.model, entry.calls, entry.total_tokens), ("gpt-6-luna", 2, 300))
        self.assertEqual(page.entries[0].command, "apply")
        self.assertEqual(page.entries[0].calls, 0)

    def test_errors_only_and_scope(self):
        errors = self.page(LLMCLIENT_REPORTS, self.llmclient, errorsOnly=True)
        self.assertEqual([entry.status for entry in errors.entries], [502, 500])
        own = self.page(LLMCLIENT_REPORTS, self.llmclient, self.non_admin_user_profile)
        self.assertEqual(own.scope, "own")
        self.assertEqual(len(own.entries), 2)

    def test_a_tools_history_is_the_prompts_that_called_it(self):
        page = self.page(MCPCLIENT_REPORTS, self.mcpclient)
        self.assertEqual([entry.created_at.day for entry in page.entries], [12, 1])
        self.assertEqual(page.entries[0].target_name, self.llmclient.name)
        self.assertEqual(page.entries[0].calls, 1)

    def test_an_invalid_cursor(self):
        with self.assertRaises(UsageQueryError):
            self.page(LLMCLIENT_REPORTS, self.llmclient, before="not-a-cursor")


class TestSummary(ResourceReportsScenario):
    """
    Test the summary of a kind, which lists the usage of every resource of the kind that the user may read.

    A resource that nobody used is listed too, and the summary's totals are those of its rows. The prompts are those of
    :class:`ResourceReportsScenario`.
    """

    def summary(self, kind: ResourceReportKind, user_profile: Optional[UserProfile] = None):
        """Return a kind's summary of May 2033."""
        query = ResourceSummaryQuery(start=START, end=END)
        retval = build_summary(kind, user_profile or self.user_profile, query)
        return retval

    def row(self, kind: ResourceReportKind, resource: Model, user_profile: Optional[UserProfile] = None):
        """Return a resource's row of its kind's summary."""
        summary = self.summary(kind, user_profile)
        for row in summary.resources:
            if row.resource_id == kind.id_of(resource):
                return row
        self.fail(f"{resource} is not in the summary")

    def test_llmclients(self):
        row = self.row(LLMCLIENT_REPORTS, self.llmclient)
        self.assertEqual((row.requests, row.errors, row.calls), (6, 2, 7))
        self.assertEqual(row.last_used_at, at(12))
        account_row = self.row(LLMCLIENT_REPORTS, self.llmclient, self.staff_user_profile)
        self.assertEqual((account_row.requests, account_row.calls), (5, 5))

    def test_api_keys_and_custom_domains(self):
        row = self.row(API_KEY_REPORTS, self.api_key)
        self.assertEqual((row.requests, row.calls, row.name), (2, 2, self.api_key.name))
        self.assertEqual(row.last_used_at, at(4))
        domain_row = self.row(CUSTOM_DOMAIN_REPORTS, self.custom_domain)
        self.assertEqual(domain_row.calls, 7)

    def test_tools(self):
        row = self.row(MCPCLIENT_REPORTS, self.mcpclient)
        self.assertEqual((row.requests, row.errors, row.calls), (2, 1, 2))
        self.assertEqual(row.last_used_at, at(12))
        account_row = self.row(MCPCLIENT_REPORTS, self.mcpclient, self.staff_user_profile)
        self.assertEqual((account_row.requests, account_row.calls), (2, 2))
        extension_row = self.row(EXTENSION_REPORTS, self.extension, self.non_admin_user_profile)
        self.assertEqual((extension_row.requests, extension_row.calls), (0, 0), "the non-admin didn't call it")
        self.assertIsNone(extension_row.last_used_at)

    def test_an_unused_resource_is_listed(self):
        mcpclient = MCPClient.objects.create(
            name=f"test_reports_unused_{self.hash_suffix}",
            user_profile=self.user_profile,
            endpoint_url="https://mcp.example.com/mcp",
        )
        self.addCleanup(MCPClient.objects.filter(pk=mcpclient.pk).delete)
        row = self.row(MCPCLIENT_REPORTS, mcpclient)
        self.assertEqual((row.requests, row.calls, row.cost), (0, 0, 0.0))
        self.assertIsNone(row.last_used_at)

    def test_the_summary_totals_its_rows(self):
        summary = self.summary(MCPCLIENT_REPORTS)
        self.assertEqual(summary.kind, "mcpclient")
        self.assertEqual(summary.totals.calls, sum(row.calls for row in summary.resources))


class TestHelpers(ResourceReportsTestBase):
    """
    Test two functions that the reports share: the lookup of a call's sibling charge, and the readable Extensions.

    Several charges are made for one LLM call, one per resource, and a report finds, for instance, the Provider of a
    call from another resource's charge. The tests use the class's resources, without the scenario's prompts.
    """

    def test_call_sibling_locator_finds_the_same_calls_provider(self):
        """Two calls of one request through two Providers: each charge finds its own call's Provider."""
        key = new_journal_key()
        first = Call(11, 1)
        second = Call(22, 2, model=JUDGE_MODEL)
        ids = self.charge([self.provider.record_locator, self.llmclient.record_locator], first, at(20), key)
        ids += self.charge([self.judge_provider.record_locator, self.llmclient.record_locator], second, at(20), key)
        self.addCleanup(Charge.objects.filter(id__in=ids).delete)
        charges = Charge.objects.filter(
            resource_locator=self.llmclient.record_locator,
            journal_key=key,
            charge_type=ChargeTypes.PROMPT_COMPLETION.value,
        ).annotate(provider_locator=call_sibling_locator("provider"))
        found = {charge.total_tokens: charge.provider_locator for charge in charges}  # type: ignore[attr-defined]
        self.assertEqual(found, {12: self.provider.record_locator, 24: self.judge_provider.record_locator})

    def test_readable_extensions(self):
        """A user sees the Extensions that their account may use, and a superuser every one."""
        private = type(self.extension).objects.create(
            slug=f"rpt-p-{self.hash_suffix}"[:32], display_name="Private", all_accounts=False
        )
        self.addCleanup(type(self.extension).objects.filter(pk=private.pk).delete)
        self.assertIn(private, EXTENSION_REPORTS.readable(self.user_profile))
        self.assertNotIn(private, EXTENSION_REPORTS.readable(self.non_admin_user_profile))
        private.accounts.add(self.account)
        self.assertIn(private, EXTENSION_REPORTS.readable(self.non_admin_user_profile))
        self.assertIn(self.extension, EXTENSION_REPORTS.readable(self.non_admin_user_profile))
