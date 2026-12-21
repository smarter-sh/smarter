"""
Test the report of an LLMClient's A/B test: the split and side-by-side figures, the verdicts, the winner and its.

promotion, the CSV, and their api.

See :mod:`smarter.apps.llmclient.experiment_report` and :mod:`smarter.apps.llmclient.api.web.experiments`.
"""

import csv
import io
import secrets
from datetime import date, timedelta
from http import HTTPStatus
from typing import Optional

import yaml
from django.test import Client
from django.urls import reverse

from smarter.apps.account.models import User, UserProfile
from smarter.apps.account.tests.factories import mortal_user_factory
from smarter.apps.account.tests.mixins import TestAccountMixin
from smarter.apps.llmclient.api.web.experiments.contract import (
    SCHEMA_ID,
    SCHEMA_PATH,
    ExperimentReportQuery,
    contract_schema,
    contract_schema_json,
)
from smarter.apps.llmclient.api.web.experiments.urls import (
    ExperimentReportApiWebReverseNames as Names,
)
from smarter.apps.llmclient.experiment_report import (
    MINIMUM_DECISIVE_PICKS,
    MINIMUM_VOTES,
    build_report,
    csv_filename,
    experiment_csv,
    experiment_names,
    report_llmclient,
)
from smarter.apps.llmclient.models import LLMClient
from smarter.apps.prompt.content_choices import VARIANT_KEY
from smarter.apps.prompt.models import (
    ContentChoice,
    ContentChoiceAnswer,
    ExperimentAssignment,
    Feedback,
    Prompt,
)
from smarter.lib.typing import SmarterDictType, required
from smarter.lib.unittest.base_classes import SmarterTestBase

SPLIT: SmarterDictType = {
    "name": "models",
    "mode": "split",
    "variants": [
        {"name": "b", "weight": 40, "prompt": {"defaultModel": "gpt-4o"}},
        {"name": "c", "weight": 10, "prompt": {"defaultTemperature": 0.1}},
    ],
}

SIDE_BY_SIDE: SmarterDictType = {
    "name": "brevity",
    "mode": "sideBySide",
    "variants": [{"name": "brief", "prompt": {"defaultSystemRole": "Be brief."}}],
}


class TestExperimentReport(TestAccountMixin):
    """Test the report of a split test, then of a side-by-side test, of one LLMClient."""

    llmclient: LLMClient
    stranger: User
    stranger_profile: UserProfile

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        prefix = f"test_experiment_report_{secrets.token_hex(4)}"
        cls.stranger, _, cls.stranger_profile = mortal_user_factory()
        cls.llmclient = LLMClient.objects.create(
            name=f"{prefix}_llmclient", user_profile=cls.non_admin_user_profile, experiment=SPLIT, feedback_buttons=True
        )
        # the control's answers are liked 40 times in 120, variant b's 90 times in 120. Variant c has 10 votes.
        cls.split_session("a", likes=40, dislikes=80)
        cls.split_session("b", likes=90, dislikes=30)
        cls.split_session("c", likes=9, dislikes=1)
        cls.split_session("b", likes=0, dislikes=0)
        # a side-by-side test, which the LLMClient doesn't run yet: 30 picks of the variant, 5 of the control,
        # 3 of both, 2 of neither, and 1 pair that waits.
        picks: list[Optional[list[int]]] = [[2]] * 30 + [[1]] * 5 + [[1, 2]] * 3 + [[]] * 2 + [None]
        for index, pick in enumerate(picks):
            cls.pair(index, pick)

    @classmethod
    def session(cls) -> Prompt:
        """A chat session of the LLMClient."""
        prompt = Prompt.objects.create(
            name=f"{cls.llmclient.name}_{secrets.token_hex(4)}",
            session_key=secrets.token_hex(32),
            llmclient=cls.llmclient,
            user_profile=cls.non_admin_user_profile,
            ip_address="192.168.1.1",
            user_agent="Mozilla/5.0",
            url="https://www.example.com/",
        )
        return prompt

    @classmethod
    def split_session(cls, variant: str, likes: int, dislikes: int) -> None:
        """A session of the split test that a variant answered, with this many likes and dislikes of its answers."""
        prompt = cls.session()
        ExperimentAssignment.objects.create(prompt=prompt, experiment="models", variant=variant)
        votes = [Feedback.Votes.LIKE.value] * likes + [Feedback.Votes.DISLIKE.value] * dislikes
        rows = [Feedback(prompt=prompt, message_id=f"m{index}", vote=vote) for index, vote in enumerate(votes)]
        Feedback.objects.bulk_create(rows)

    @classmethod
    def pair(cls, index: int, picks: Optional[list[int]]) -> None:
        """A pair of the side-by-side test, the control's answer first, with its pick, or none."""
        prompt = cls.session()
        choice = ContentChoice.objects.create(
            prompt=prompt,
            message_id=f"pair{index}",
            kind=ContentChoice.Kinds.PAIR,
            question="Which answer do you prefer?",
            options=[
                {"title": "Answer 1", "content": "The control's answer.", VARIANT_KEY: "a"},
                {"title": "Answer 2", "content": "Brief.", VARIANT_KEY: "brief"},
            ],
            min_picks=0,
            max_picks=2,
            experiment="brevity",
        )
        if picks is not None:
            ContentChoiceAnswer.objects.create(content_choice=choice, picks=picks)

    @classmethod
    def tearDownClass(cls):
        try:
            Prompt.objects.filter(llmclient=cls.llmclient).delete()
            cls.llmclient.delete()
            UserProfile.objects.filter(pk=cls.stranger_profile.pk).delete()
            cls.stranger_profile.account.delete()
            cls.stranger.delete()
        finally:
            super().tearDownClass()

    def run_side_by_side(self) -> None:
        """Make the side-by-side test the LLMClient's current one, until the test ends."""
        LLMClient.objects.filter(pk=self.llmclient.pk).update(experiment=SIDE_BY_SIDE)
        self.llmclient.refresh_from_db()

        def restore():
            LLMClient.objects.filter(pk=self.llmclient.pk).update(experiment=SPLIT)
            self.llmclient.refresh_from_db()

        self.addCleanup(restore)

    # -------------------------------------------------------------------------
    # the report
    # -------------------------------------------------------------------------
    def test_who_may_read_it(self):
        self.assertEqual(report_llmclient(self.non_admin_user_profile, self.llmclient.pk), self.llmclient)
        self.assertIsNone(report_llmclient(self.stranger_profile, self.llmclient.pk))

    def test_the_experiments(self):
        self.assertEqual(experiment_names(self.llmclient), ["models", "brevity"])
        self.run_side_by_side()
        self.assertEqual(experiment_names(self.llmclient), ["brevity", "models"])

    def test_a_split_test(self):
        report = build_report(self.llmclient, ExperimentReportQuery())
        self.assertEqual((report.experiment, report.mode, report.running), ("models", "split", True))
        self.assertEqual(report.minimum, MINIMUM_VOTES)
        rows = {row.variant: row for row in report.variants}
        self.assertEqual(list(rows), ["a", "b", "c"])
        self.assertEqual((rows["a"].weight, rows["a"].verdict, rows["a"].p_value), (50, "control", None))
        self.assertEqual((rows["b"].sessions, rows["b"].likes, rows["b"].dislikes), (2, 90, 30))
        self.assertEqual(rows["b"].like_rate, 0.75)
        self.assertEqual(rows["b"].verdict, "better")
        self.assertLess(required(rows["b"].p_value, "p_value"), report.significance_level)
        self.assertEqual(rows["c"].verdict, "too_few")
        self.assertEqual(rows["b"].changes, {"defaultModel": "gpt-4o"})
        self.assertEqual(report.winner, "b")
        promotion = yaml.safe_load(required(report.promotion, "promotion"))
        self.assertEqual(promotion, {"spec": {"config": {"prompt": {"defaultModel": "gpt-4o"}}}})

    def test_a_side_by_side_test(self):
        self.run_side_by_side()
        report = build_report(self.llmclient, ExperimentReportQuery())
        self.assertEqual(
            (report.experiment, report.mode, report.minimum), ("brevity", "sideBySide", MINIMUM_DECISIVE_PICKS)
        )
        control, brief = report.variants
        self.assertEqual((brief.pairs, brief.preferred, brief.control_preferred), (41, 30, 5))
        self.assertEqual((brief.both, brief.neither, brief.waiting), (3, 2, 1))
        self.assertEqual((control.pairs, control.preferred, control.verdict), (41, 5, "control"))
        self.assertEqual(brief.verdict, "better")
        self.assertEqual(report.winner, "brief")
        self.assertIn("Be brief.", required(report.promotion, "promotion"))

    def test_an_experiment_that_the_llmclient_no_longer_runs(self):
        """Its variants are those that its data names, without their changes, so it has no promotion."""
        report = build_report(self.llmclient, ExperimentReportQuery(experiment="brevity"))
        self.assertEqual((report.mode, report.running, report.winner), ("sideBySide", False, "brief"))
        self.assertEqual(report.variants[1].changes, {})
        self.assertIsNone(report.promotion)
        self.assertIsNone(report.variants[0].weight)

    def test_a_range_of_days(self):
        tomorrow = date.today() + timedelta(days=1)
        report = build_report(self.llmclient, ExperimentReportQuery(start=tomorrow))
        self.assertEqual(sum(row.sessions for row in report.variants), 0)
        self.assertIsNone(report.winner)
        yesterday = date.today() - timedelta(days=1)
        report = build_report(self.llmclient, ExperimentReportQuery(start=yesterday, end=tomorrow))
        self.assertEqual(sum(row.sessions for row in report.variants), 4)

    def test_an_llmclient_without_experiments(self):
        llmclient = LLMClient.objects.create(
            name=f"test_no_experiment_{secrets.token_hex(4)}", user_profile=self.non_admin_user_profile
        )
        self.addCleanup(llmclient.delete)
        report = build_report(llmclient, ExperimentReportQuery())
        self.assertEqual((report.experiment, report.mode, report.variants, report.experiments), (None, None, [], []))
        self.assertEqual(
            experiment_csv(llmclient, ExperimentReportQuery()).strip(), "created,session,variant,likes,dislikes"
        )

    # -------------------------------------------------------------------------
    # the CSV
    # -------------------------------------------------------------------------
    def test_the_csv_of_a_split_test(self):
        rows = list(csv.DictReader(io.StringIO(experiment_csv(self.llmclient, ExperimentReportQuery()))))
        self.assertEqual(
            [(row["variant"], row["likes"], row["dislikes"]) for row in rows][:2],
            [("a", "40", "80"), ("b", "90", "30")],
        )
        self.assertEqual(len(rows), 4)

    def test_the_csv_of_a_side_by_side_test(self):
        query = ExperimentReportQuery(experiment="brevity")
        rows = list(csv.DictReader(io.StringIO(experiment_csv(self.llmclient, query))))
        self.assertEqual(len(rows), 41)
        self.assertEqual((rows[0]["variant"], rows[0]["variant_shown"], rows[0]["pick"]), ("brief", "2", "variant"))
        picks = [row["pick"] for row in rows]
        self.assertEqual([picks.count(pick) for pick in ("control", "both", "neither", "waiting")], [5, 3, 2, 1])
        self.assertNotIn("Brief.", experiment_csv(self.llmclient, query))

    def test_csv_filename(self):
        name = csv_filename(self.llmclient, "models", date(2026, 12, 20))
        self.assertEqual(name, f"{self.llmclient.name}-models-2026-12-20.csv")
        self.assertTrue(csv_filename(self.llmclient, None).startswith(f"{self.llmclient.name}-experiment-"))

    # -------------------------------------------------------------------------
    # the api
    # -------------------------------------------------------------------------
    def client_of(self, user) -> Client:
        """A client signed in as a user."""
        client = Client()
        client.force_login(user)
        self.addCleanup(client.logout)
        return client

    def test_report_api(self):
        url = reverse(f"{Names.namespace}:{Names.report}", kwargs={"llmclient_id": self.llmclient.pk})
        response = self.client_of(self.non_admin_user).get(url, {"experiment": "brevity"})
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        data = response.json()
        self.assertEqual(
            (data["experiment"], data["llmclientId"], data["winner"]), ("brevity", self.llmclient.pk, "brief")
        )
        self.assertEqual(data["variants"][1]["controlPreferred"], 5)

    def test_csv_api(self):
        url = reverse(f"{Names.namespace}:{Names.csv}", kwargs={"llmclient_id": self.llmclient.pk})
        response = self.client_of(self.non_admin_user).get(url)
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertTrue(response["Content-Type"].startswith("text/csv"))
        self.assertIn(f'filename="{self.llmclient.name}-models-', response["Content-Disposition"])
        self.assertTrue(response.content.decode().startswith("created,session,variant"))

    def test_api_refuses_a_stranger_and_a_bad_query(self):
        stranger = self.client_of(self.stranger)
        for name in (Names.report, Names.csv):
            url = reverse(f"{Names.namespace}:{name}", kwargs={"llmclient_id": self.llmclient.pk})
            self.assertEqual(stranger.get(url).status_code, HTTPStatus.NOT_FOUND, name)
            response = self.client_of(self.non_admin_user).get(url, {"start": "not a date"})
            self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST, name)


class TestExperimentReportContract(SmarterTestBase):
    """The contract's JSON Schema, and that the committed one is current."""

    def test_schema_is_current(self):
        committed = SCHEMA_PATH.read_text(encoding="utf-8")
        self.assertEqual(
            contract_schema_json(),
            committed,
            "experiment-report.schema.json is out of date. Run `make experiment-report-contract`, and commit it.",
        )

    def test_schema(self):
        schema = contract_schema()
        self.assertEqual(schema["$id"], SCHEMA_ID)
        for name in ("ExperimentReport", "ExperimentVariantRow", "ExperimentReportQuery"):
            self.assertIn(name, schema["$defs"])
