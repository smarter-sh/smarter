"""Test :mod:`smarter.apps.backoffice.provider.context_windows`, its task, and the harness's :mod:`~.compaction.window`."""

from unittest.mock import patch

from smarter.apps.backoffice.provider.context_windows import (
    cached_context_window,
    save_context_window,
)
from smarter.apps.backoffice.provider.models import Provider, ProviderModel
from smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.compaction import (
    window,
)
from smarter.apps.backoffice.provider.tasks.context_windows import (
    save_learned_context_window,
)
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.common.conf import smarter_settings

from .base_classes import TestProviderQueuedTasksMixin


class TestContextWindows(TestAccountMixin, TestProviderQueuedTasksMixin):
    """A model's window is read from its row, and a rejection's window replaces a larger one."""

    def setUp(self):
        super().setUp()
        name = f"test_context_windows_{self.hash_suffix}"
        self.addCleanup(Provider.objects.filter(name=name).delete)
        self.provider = Provider.objects.create(
            name=name, user_profile=self.user_profile, base_url="https://api.example.com/v1/"
        )
        self.model = ProviderModel.objects.create(provider=self.provider, name="test-window-model")
        cached_context_window.invalidate(self.provider.pk, self.model.name)
        window.LEARNED_CONTEXT_WINDOWS.clear()
        self.addCleanup(window.LEARNED_CONTEXT_WINDOWS.clear)

    def test_an_unknown_window(self):
        self.assertIsNone(cached_context_window(self.provider.pk, self.model.name))
        self.assertIsNone(cached_context_window(self.provider.pk, "no-such-model"))

    def test_a_rejection_teaches_the_window(self):
        self.assertTrue(save_context_window(self.provider.pk, self.model.name, 128_000))
        self.assertEqual(cached_context_window(self.provider.pk, self.model.name), 128_000)
        # a larger window doesn't replace a smaller one, and a smaller one does.
        self.assertFalse(save_context_window(self.provider.pk, self.model.name, 200_000))
        self.assertTrue(save_context_window(self.provider.pk, self.model.name, 64_000))
        self.model.refresh_from_db()
        self.assertEqual(self.model.context_window, 64_000)
        self.assertFalse(save_context_window(self.provider.pk, "no-such-model", 64_000))

    def test_the_task(self):
        save_learned_context_window(self.provider.pk, self.model.name, 32_000)
        self.model.refresh_from_db()
        self.assertEqual(self.model.context_window, 32_000)

    def test_the_harness_reads_learned_then_listed_then_default(self):
        name = self.provider.name
        model = self.model.name
        self.assertEqual(
            window.context_window(self.provider.pk, name, model), smarter_settings.llm_default_context_window
        )
        self.model.context_window = 200_000
        self.model.save()
        cached_context_window.invalidate(self.provider.pk, model)
        self.assertEqual(window.context_window(self.provider.pk, name, model), 200_000)
        window.learn_context_window(self.provider.pk, name, model, 100_000)
        self.assertEqual(window.context_window(self.provider.pk, name, model), 100_000)
        self.provider_tasks["save_learned_context_window"].delay.assert_called_once_with(
            provider_id=self.provider.pk, model=model, context_window=100_000
        )
        # a larger one is not learned.
        window.learn_context_window(self.provider.pk, name, model, 150_000)
        self.assertEqual(window.learned_context_window(name, model), 100_000)

    def test_a_harness_without_a_provider_row(self):
        with patch.object(window, "cached_context_window") as cached:
            self.assertEqual(window.context_window(None, None, "m"), smarter_settings.llm_default_context_window)
        cached.assert_not_called()
        window.learn_context_window(None, None, "m", 8_000)
        self.assertEqual(window.context_window(None, None, "m"), 8_000)
        self.provider_tasks["save_learned_context_window"].delay.assert_not_called()

    def test_the_request_limit(self):
        self.assertEqual(window.request_token_limit(128_000, 4_096, 32_000), 32_000)
        self.assertEqual(window.request_token_limit(16_000, 4_000, 32_000), 12_000)
        self.assertEqual(window.request_token_limit(16_000, None, 32_000), 16_000)
        self.assertEqual(window.request_token_limit(4_000, 8_000, 32_000), window.MINIMUM_REQUEST_TOKENS)
