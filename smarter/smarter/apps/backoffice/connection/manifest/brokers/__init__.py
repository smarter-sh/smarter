# pylint: disable=W0718
"""
The brokers of the kinds ApiConnection and SqlConnection, and the exception that they raise.

A broker executes the cli's commands, such as ``apply``, ``describe`` and ``delete``, for one kind of resource, and
converts between its manifest and its Django model.

- :class:`~smarter.apps.backoffice.connection.manifest.brokers.api_connection.SAMApiConnectionBroker`
- :class:`~smarter.apps.backoffice.connection.manifest.brokers.sql_connection.SAMSqlConnectionBroker`
- :class:`~smarter.apps.backoffice.connection.manifest.brokers.connection_base.SAMConnectionBaseBroker`, which both
  extend
"""

from smarter.lib.manifest.broker import SAMBrokerError


class SAMConnectionBrokerError(SAMBrokerError):
    """Report that a broker couldn't execute a command for a connection, e.g. because saving it failed."""

    @property
    def get_formatted_err_message(self):
        """
        Return the title of the error in the api's response.

        :returns: ``Smarter Connection Manifest Broker Error``.
        """
        return "Smarter Connection Manifest Broker Error"
