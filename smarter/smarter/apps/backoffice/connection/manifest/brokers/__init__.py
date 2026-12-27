# pylint: disable=W0718
"""The brokers of the kinds ApiConnection and SqlConnection."""

from smarter.lib.manifest.broker import SAMBrokerError


class SAMConnectionBrokerError(SAMBrokerError):
    """Base exception for Smarter API Connection Broker handling."""

    @property
    def get_formatted_err_message(self):
        """Return the error message prefix for Connection broker errors."""
        return "Smarter Connection Manifest Broker Error"
