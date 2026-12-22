"""Test the Model costs reports, :mod:`smarter.apps.backoffice.provider.reports.model_costs`."""

from datetime import date
from decimal import Decimal
from typing import Optional

from smarter.apps.backoffice.provider.api.web.reports.usage_contract import (
    ModelCostDetailQuery,
    ModelCostDetailReport,
    ModelCostRow,
    ModelCostsQuery,
    ModelCostsReport,
)
from smarter.apps.backoffice.provider.reports.model_costs import (
    build_model_costs,
    build_model_detail,
    cost_per_million,
    model_price,
    prices_url,
    provider_locators,
    providers_of,
)
from smarter.apps.backoffice.provider.reports.usage import TOTALS_FIELDS
from smarter.apps.backoffice.provider.tests.usage_fixtures import (
    LUNA,
    LUNA_MINI,
    UNPRICED,
    ProviderUsageTestBase,
)
from smarter.apps.core.account.models import ChargeTypes, LLMPrices, UserProfile
from smarter.lib.reports.periods import UsageQueryError
from smarter.lib.reports.remainder import UNATTRIBUTED
from smarter.lib.reports.tests.footing import assert_foots

NOVEMBER = {"start": date(2026, 11, 1), "end": date(2026, 11, 30)}


class TestModelCosts(ProviderUsageTestBase):
    """What each user sees of the models' costs.

    A report covers every Provider, so the tests read the test Provider's rows.
    """

    price: LLMPrices

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.price = LLMPrices.objects.create(
            charge_type=ChargeTypes.PROMPT_COMPLETION.value,
            provider=cls.provider.name,
            model=LUNA,
            price=Decimal("2.00"),
            input_price=Decimal("1.00"),
            output_price=Decimal("4.00"),
        )

    @classmethod
    def tearDownClass(cls):
        try:
            LLMPrices.objects.filter(pk=cls.price.pk).delete()
        finally:
            super().tearDownClass()

    def report(self, user_profile: UserProfile, **query) -> ModelCostsReport:
        """The models' costs in November 2026, as a user sees them."""
        retval = build_model_costs(user_profile, ModelCostsQuery(**{**NOVEMBER, **query}))
        return retval

    def rows(self, report: ModelCostsReport) -> dict[str, ModelCostRow]:
        """The test Provider's rows of a report, by model."""
        return {row.model: row for row in report.models if row.provider_id == self.provider.pk}

    def detail(self, user_profile: UserProfile, model: str, **query) -> ModelCostDetailReport:
        """One of the test Provider's models in November 2026, as a user sees it."""
        fields = {**NOVEMBER, "provider": self.provider.pk, "model": model, **query}
        retval = build_model_detail(user_profile, self.provider, ModelCostDetailQuery(**fields))
        return retval

    def test_a_superuser_sees_every_model(self):
        report = self.report(self.user_profile)
        self.assertEqual(report.scope, "all")
        rows = self.rows(report)
        self.assertEqual(set(rows), {LUNA, LUNA_MINI, UNPRICED})
        luna = rows[LUNA]
        self.assertEqual(luna.provider_name, self.provider.name)
        self.assertEqual((luna.requests, luna.total_tokens, luna.unpriced_requests), (2, 450, 0))
        self.assertAlmostEqual(luna.cost, 0.45)
        self.assertEqual(luna.cost_per_million, 1000.0)
        self.assertTrue(luna.is_priced)
        assert luna.last_called_at is not None
        self.assertEqual(luna.last_called_at.date(), date(2026, 11, 3))
        unpriced = rows[UNPRICED]
        self.assertEqual((unpriced.requests, unpriced.unpriced_requests, unpriced.cost), (1, 1, 0.0))
        self.assertIsNone(unpriced.cost_per_million)
        self.assertFalse(unpriced.is_priced)

    def test_the_rows_add_up(self):
        """Whole reports have the aggregated calls, which name no model, in one row; the periods add up too."""
        report = self.report(self.user_profile)
        assert_foots(self, report.models, report.totals, TOTALS_FIELDS, "models")
        assert_foots(self, report.periods, report.totals, TOTALS_FIELDS, "periods")
        unattributed = [row for row in report.models if row.model == UNATTRIBUTED]
        self.assertEqual(len(unattributed), 1)
        self.assertGreaterEqual(unattributed[0].requests, 3)
        self.assertIsNone(unattributed[0].provider_id)

    def test_the_costliest_are_first(self):
        costs = [row.cost for row in self.report(self.user_profile).models if row.model != UNATTRIBUTED]
        self.assertEqual(costs, sorted(costs, reverse=True))

    def test_an_administrator_sees_their_account(self):
        """Account A's calls: the staff user's and the non-admin's, not the other account's."""
        report = self.report(self.staff_user_profile)
        self.assertEqual(report.scope, "account")
        self.assertEqual(set(self.rows(report)), {LUNA})
        self.assertEqual(report.totals.requests, 2)
        self.assertIsNone(report.prices_url)
        assert_foots(self, report.models, report.totals, TOTALS_FIELDS, "models")

    def test_a_user_sees_their_own(self):
        report = self.report(self.non_admin_user_profile)
        self.assertEqual(report.scope, "own")
        self.assertEqual(report.totals.requests, 1)
        self.assertAlmostEqual(report.totals.cost, 0.30)

    def test_an_invalid_range(self):
        with self.assertRaises(UsageQueryError):
            self.report(self.user_profile, start=date(2026, 12, 1))

    def test_a_models_detail(self):
        """Its price, its users, accounts and sources, which add up to its totals."""
        report = self.detail(self.user_profile, LUNA)
        self.assertEqual((report.provider_name, report.model), (self.provider.name, LUNA))
        self.assertEqual(report.totals.requests, 2)
        assert report.price is not None
        self.assertEqual((report.price.price, report.price.input_price, report.price.output_price), (2.0, 1.0, 4.0))
        names = {user.username for user in report.users}
        self.assertEqual(names, {self.staff_user.username, self.non_admin_user.username})
        self.assertEqual({source.name for source in report.sources}, {self.llmclient.name, self.proxy.name})
        for name in ("periods", "users", "accounts", "sources"):
            assert_foots(self, getattr(report, name), report.totals, TOTALS_FIELDS, name)

    def test_a_models_detail_is_scoped(self):
        report = self.detail(self.non_admin_user_profile, LUNA)
        self.assertEqual(report.totals.requests, 1)
        self.assertEqual([user.username for user in report.users], [self.non_admin_user.username])
        other = self.detail(self.non_admin_user_profile, LUNA_MINI)
        self.assertEqual(other.totals.requests, 0)

    def test_an_unpriced_models_detail(self):
        report = self.detail(self.user_profile, UNPRICED)
        self.assertIsNone(report.price)
        self.assertEqual(report.totals.unpriced_requests, 1)

    def test_a_dated_release_has_its_base_models_price(self):
        price = model_price(self.provider, f"{LUNA}-2026-07-18")
        assert price is not None
        self.assertEqual(price.model, LUNA)

    def test_helpers(self):
        self.assertIsNone(cost_per_million(0.0, 0))
        self.assertEqual(cost_per_million(0.5, 250_000), 2.0)
        self.assertEqual(prices_url(self.admin_user), "/admin/account/llmprices/")
        self.assertIsNone(prices_url(self.staff_user))
        self.assertIn(self.provider.record_locator, provider_locators())
        locator = self.provider.record_locator
        found: dict[str, Optional[object]] = dict(providers_of({locator, "provider-!"}))
        self.assertEqual(found, {locator: self.provider})
