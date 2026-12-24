"""Test the journal entry and the charge of a media call."""

from unittest.mock import MagicMock, patch

from smarter.apps.backoffice.llmtool.media.charges import (
    MediaPayer,
    MediaUsage,
    charge_media,
)
from smarter.apps.core.account.models import ChargeTypes
from smarter.lib.unittest.base_classes import SmarterTestBase

CHARGES = "smarter.apps.backoffice.llmtool.media.charges"
"""The module whose imports the tests patch."""


class TestChargeMedia(SmarterTestBase):
    """Test charge_media()."""

    def charge(self, usage: MediaUsage) -> tuple[MagicMock, MagicMock]:
        """Charge a transcription, and return the patched journal and charge functions."""
        payer = MediaPayer("llmclient-4", ["llmclient-4", "user-1"], 7)
        with (
            patch(f"{CHARGES}.journal_model_call", return_value="journal-key") as journal,
            patch(f"{CHARGES}.charge_model_call") as charge,
        ):
            charge_media(
                self.charge,
                payer,
                kind="transcription",
                provider_name="openai",
                provider_locator="provider-1",
                model="gpt-transcribe",
                usage=usage,
            )
        return journal, charge

    def test_tokens(self):
        """The call is journaled under the LLMClient, and charged as media to the payers and the Provider."""
        journal, charge = self.charge(MediaUsage(30, 8, 38))
        kwargs = journal.call_args.kwargs
        self.assertEqual(kwargs["resource_locator"], "llmclient-4")
        self.assertEqual(kwargs["user_id"], 7)
        self.assertEqual(kwargs["request"], {"provider": "openai", "model": "gpt-transcribe", "media": "transcription"})
        self.assertEqual(kwargs["response"]["usage"]["totalTokens"], 38)
        self.assertEqual(charge.call_args.args, (["llmclient-4", "user-1", "provider-1"], 30, 8, 38))
        self.assertEqual(charge.call_args.kwargs["charge_type"], ChargeTypes.MEDIA)
        self.assertEqual(charge.call_args.kwargs["journal_key"], "journal-key")

    def test_seconds(self):
        """A model that counts seconds of audio has them journaled."""
        journal, _ = self.charge(MediaUsage(seconds=4.5))
        self.assertEqual(journal.call_args.kwargs["request"]["seconds"], 4.5)
