"""Test the task that records a Proxy's requests, :mod:`smarter.apps.proxy.tasks.reports.usage`."""

import uuid
from decimal import Decimal
from unittest.mock import patch

from smarter.apps.proxy.models import Proxy, ProxyRequestRecord
from smarter.apps.proxy.tasks.reports.usage import PATH_MAX_LENGTH, record_proxy_request
from smarter.lib.drf.models import SmarterAuthToken

from .base_classes import ProxyTestBase

PRICES = "smarter.apps.proxy.tasks.reports.usage.LLMPrices.cost_of"


class TestRecordProxyRequest(ProxyTestBase):
    """Record_proxy_request writes a priced record, which keeps names and never fails on a missing row."""

    test_proxy: Proxy

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.test_proxy = cls.create_proxy("test_tasks_usage")

    @classmethod
    def tearDownClass(cls):
        ProxyRequestRecord.objects.filter(proxy=cls.test_proxy).delete()
        cls.test_proxy.delete()
        super().tearDownClass()

    def record(self, **overrides):
        """Run the task, as a worker would."""
        kwargs = {
            "proxy_id": self.test_proxy.pk,
            "user_profile_id": self.staff_user_profile.pk,
            "key_id": None,
            "method": "POST",
            "path": "chat/completions",
            "status": 200,
            "model": "gpt-6-luna",
            "prompt_tokens": 10,
            "completion_tokens": 5,
            "total_tokens": 15,
            "elapsed_ms": 250,
            **overrides,
        }
        return record_proxy_request(**kwargs)

    def test_records_a_priced_request(self):
        with patch(PRICES, return_value=Decimal("0.0015")) as cost_of:
            record_id = self.record()
        record = ProxyRequestRecord.objects.get(pk=record_id)
        self.assertEqual(record.account_id, self.account.pk)  # type: ignore[attr-defined]
        self.assertEqual(record.username, self.staff_user.username)
        self.assertEqual((record.prompt_tokens, record.completion_tokens, record.total_tokens), (10, 5, 15))
        self.assertEqual(record.cost, Decimal("0.0015"))
        self.assertEqual(record.elapsed_ms, 250)
        self.assertEqual(record.model, "gpt-6-luna")
        self.assertIsNone(record.key_id)
        self.assertEqual(cost_of.call_args.kwargs["total_tokens"], 15)
        self.assertEqual(cost_of.call_args.kwargs["provider"], self.provider.name)
        self.assertEqual(str(record), f"{self.test_proxy.pk} POST chat/completions 200")

    def test_keeps_the_api_keys_name(self):
        api_key, _ = SmarterAuthToken.objects.create(  # type: ignore[misc]
            user_profile=self.staff_user_profile, user=self.staff_user, name="test_tasks_usage_key"
        )
        self.addCleanup(api_key.delete)
        record_id = self.record(key_id=str(api_key.key_id))
        record = ProxyRequestRecord.objects.get(pk=record_id)
        self.assertEqual(record.key_id, api_key.key_id)
        self.assertEqual(record.key_name, "test_tasks_usage_key")

    def test_a_deleted_key_has_no_name(self):
        record_id = self.record(key_id=str(uuid.uuid4()))
        self.assertEqual(ProxyRequestRecord.objects.get(pk=record_id).key_name, "")

    def test_an_unpriced_failure(self):
        """A refused request has no tokens, so it costs nothing, and isn't priced."""
        with patch(PRICES) as cost_of:
            record_id = self.record(status=402, model=None, prompt_tokens=0, completion_tokens=0, total_tokens=0)
        cost_of.assert_not_called()
        record = ProxyRequestRecord.objects.get(pk=record_id)
        self.assertEqual((record.status, record.cost, record.model), (402, Decimal("0"), ""))

    def test_a_long_path_is_cut(self):
        record_id = self.record(path="x" * (PATH_MAX_LENGTH + 50))
        self.assertEqual(len(ProxyRequestRecord.objects.get(pk=record_id).path), PATH_MAX_LENGTH)

    def test_missing_proxy_or_user(self):
        self.assertIsNone(self.record(proxy_id=999999999))
        self.assertIsNone(self.record(user_profile_id=999999999))
