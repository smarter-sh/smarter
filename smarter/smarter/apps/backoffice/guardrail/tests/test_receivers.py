"""
Test :mod:`smarter.apps.backoffice.guardrail.receivers` and :mod:`smarter.apps.backoffice.guardrail.signals`.

.. note::

    **Experimental.** The Guardrail was designed and coded by Claude Code (Anthropic's
    Claude Opus 5.5), with Lawrence McDaniel as co-author. It is experimental, and will
    be documented.
"""

import logging

from django.dispatch import Signal

from smarter.apps.backoffice.guardrail import receivers, signals
from smarter.apps.backoffice.guardrail.services import GuardrailPipeline
from smarter.lib.unittest.log_capture import WrappedLoggerCapture

from .base_classes import GuardrailTestBase, input_messages

SIGNALS = ("guardrail_called", "guardrail_triggered", "guardrail_blocked", "guardrail_escalated", "guardrail_failed")


class TestGuardrailReceivers(GuardrailTestBase):
    """Test the signals and their receivers."""

    def setUp(self):
        super().setUp()
        self.capture = WrappedLoggerCapture(self, receivers.logger)

    def test_signals(self):
        """Test that each signal is a Django Signal, with a receiver."""
        for name in SIGNALS:
            self.assertIsInstance(getattr(signals, name), Signal, name)
            self.assertTrue(getattr(signals, name).has_listeners(), name)

    def test_model_receivers(self):
        """Test that creating and deleting a Guardrail is logged."""
        g = self.create_guardrail("test_receivers_model")
        g.delete()
        logged = self.capture.text()
        self.assertIn("created", logged)
        self.assertIn("guardrail_deleted", logged)

    def test_pipeline_signals_are_logged(self):
        """Test that a block, and an escalation, are logged, without the text that triggered them."""
        block = self.new_guardrail("test_receivers_block", priority=2, message="Blocked.")
        escalate = self.new_guardrail("test_receivers_escalate", action="escalate", priority=1, severity=5)
        GuardrailPipeline([block, escalate]).run_pre(input_messages("a forbidden secret"))
        logged = self.capture.text()
        self.assertIn("escalated the input to human review, severity 5", logged)
        self.assertIn("blocked the input: Blocked.", logged)
        self.assertNotIn("a forbidden secret", logged)

    def test_failed_is_logged(self):
        """Test that a failed guardrail is logged."""
        signals.guardrail_failed.send(
            sender=self.__class__,
            guardrail=self.new_guardrail("test_receivers_failed"),
            stage="output",
            error="provider down",
            fail_closed=True,
        )
        self.assertIn("failed on the output, and blocked it: provider down", self.capture.text())

    def test_called_is_logged(self):
        """Test that a request to a Guardrail's api is logged at DEBUG, with the Guardrail's id."""
        guardrail = self.new_guardrail("test_receivers_called")
        signals.guardrail_called.send(sender=self.__class__, guardrail=guardrail, request=None)
        logged = self.capture.text(logging.DEBUG)
        self.assertIn("handle_guardrail_called()", logged)
        self.assertIn(f"(id {guardrail.pk})", logged)
