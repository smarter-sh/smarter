"""Test the onboarding hints' api view and state, :mod:`smarter.apps.backoffice.console.dashboard.views.onboarding`, and their model."""

import re
from http import HTTPStatus
from unittest import mock

from django.test import Client
from django.urls import reverse

from smarter.apps.backoffice.console.dashboard.views import onboarding
from smarter.apps.backoffice.console.models import (
    OnboardingHint,
    OnboardingHints,
    OnboardingOutcomes,
)
from smarter.apps.backoffice.console.views.api.urls import (
    ConsoleApiReverseNames,
)
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.lib import json
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.unittest.console_source import console_source

SWITCH = SmarterWaffleSwitches.ENABLE_WEB_CONSOLE_ONBOARDING_HINTS
ONBOARDING_CONST = "packages/smarter-onboarding/src/lib/const.ts"
"""@smarter/onboarding's hints and outcomes, in the web console's repository, smarter-sh/smarter-console."""


class TestOnboardingSeenView(TestAccountMixin):
    """Test OnboardingSeenView, which records what a user did with a hint, and the page's onboarding state."""

    def setUp(self):
        super().setUp()
        self.client = Client()
        self.addCleanup(self.client.logout)
        self.url = reverse(f"{ConsoleApiReverseNames.namespace}:{ConsoleApiReverseNames.onboarding_seen}")
        self.addCleanup(self.forget_hints)
        self.forget_hints()

    def forget_hints(self):
        """Make the non-admin user a user who has seen no hint."""
        OnboardingHint.objects.filter(user=self.non_admin_user).delete()
        onboarding.seen_onboarding_hints.invalidate(self.non_admin_user.pk)

    def post(self, body: object, status: int = HTTPStatus.OK) -> dict:
        self.client.force_login(self.non_admin_user)
        response = self.client.post(self.url, data=json.dumps(body), content_type="application/json")
        self.assertEqual(response.status_code, status, response.content[:300])
        return json.loads(response.content)

    def test_records_a_hint_once(self):
        """Test that the first outcome is kept, and that the response lists the seen hints in their order."""
        self.assertEqual(self.post({"hint": "workbench_tour", "outcome": "completed"}), {"seen": ["workbench_tour"]})
        data = self.post({"hint": "sidebar_llmclients", "outcome": "clicked"})
        self.assertEqual(data, {"seen": ["sidebar_llmclients", "workbench_tour"]})
        self.post({"hint": "sidebar_llmclients", "outcome": "dismissed"})
        hint = OnboardingHint.objects.get(user=self.non_admin_user, hint=OnboardingHints.SIDEBAR_LLMCLIENTS)
        self.assertEqual(hint.outcome, OnboardingOutcomes.CLICKED)
        self.assertEqual(str(hint), f"{self.non_admin_user}: sidebar_llmclients (clicked)")

    def test_invalid_body(self):
        """Test that an unknown hint or outcome, an extra key, or a body that isn't JSON is a 400 that records nothing."""
        for body in (
            {"hint": "a_future_hint", "outcome": "clicked"},
            {"hint": "workbench_tour", "outcome": "loved_it"},
            {"hint": "workbench_tour", "outcome": "clicked", "extra": True},
            {},
        ):
            with self.subTest(body=body):
                self.post(body, status=HTTPStatus.BAD_REQUEST)
        self.client.force_login(self.non_admin_user)
        response = self.client.post(self.url, data="not json", content_type="application/json")
        self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST)
        self.assertFalse(OnboardingHint.objects.filter(user=self.non_admin_user).exists())

    def test_anonymous(self):
        self.assertEqual(self.client.post(self.url).status_code, HTTPStatus.FOUND)

    def test_unresolved_user(self):
        """Test that a user whom get_resolved_user() can't resolve is refused, rather than an error."""
        self.client.force_login(self.non_admin_user)
        with mock.patch.object(onboarding, "get_resolved_user", return_value=None):
            self.assertEqual(self.client.post(self.url).status_code, HTTPStatus.UNAUTHORIZED)

    def test_the_model_has_the_react_packages_hints_and_outcomes(self):
        """
        Test that the model has every hint and outcome that the installed console release may record.

        The model may have more: a hint is added here first, and the console's next release then shows it.
        """
        source = console_source(ONBOARDING_CONST)
        for name, choices in (("OnboardingHints", OnboardingHints), ("OnboardingOutcomes", OnboardingOutcomes)):
            with self.subTest(name=name):
                block = re.search(rf"export const {name} = \{{(.*?)\}} as const;", source, re.S)
                self.assertIsNotNone(block, f"{name} not found in {ONBOARDING_CONST}")
                values = set(re.findall(r':\s*"([a-z_]+)"', block.group(1)))  # type: ignore[union-attr]
                self.assertTrue(values)
                self.assertLessEqual(values, set(choices.values))
