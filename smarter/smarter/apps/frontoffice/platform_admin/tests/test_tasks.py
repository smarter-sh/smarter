"""
Test the platform_admin app's Celery tasks.

The tasks are called directly, which runs them synchronously, in this process.
"""

from unittest.mock import patch

from smarter.apps.frontoffice.platform_admin.pricing.checker import (
    LLMPriceCheckerResult,
)
from smarter.apps.frontoffice.platform_admin.tasks.llm_prices import check_llm_prices
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestCheckLLMPricesTask(SmarterTestBase):
    """Test that check_llm_prices returns how many models' prices the Smarter LLM Price Checker changed."""

    def test_counts_the_changed_prices(self):
        results = [
            LLMPriceCheckerResult(url="https://example.com/a", checked=2, changed=1),
            LLMPriceCheckerResult(url="https://example.com/b", checked=1, changed=1, refused=["x: y"]),
            LLMPriceCheckerResult(url="https://example.com/c", error="HTTP 503"),
        ]
        with patch(
            "smarter.apps.frontoffice.platform_admin.pricing.checker.check_llm_prices", return_value=results
        ) as check:
            self.assertEqual(check_llm_prices(), 2)
        check.assert_called_once_with()

    def test_nothing_to_check(self):
        with patch("smarter.apps.frontoffice.platform_admin.pricing.checker.check_llm_prices", return_value=[]):
            self.assertEqual(check_llm_prices(), 0)
