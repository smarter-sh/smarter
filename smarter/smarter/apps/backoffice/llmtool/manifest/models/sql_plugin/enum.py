"""
The keys of a SqlPlugin manifest.

The brokers, the plugin and the tests use them instead of writing the keys as text.
"""

from smarter.lib.manifest.enum import SmarterEnumAbstract


class SAMSqlPluginSpecSqlData(SmarterEnumAbstract):
    """The keys of ``spec.sqlData`` in a SqlPlugin manifest."""

    SQL_QUERY = "sqlQuery"
    """The SQL statement."""

    ACCESS = "access"
    """Whether the statement reads, or changes rows."""

    PARAMETERS = "parameters"
    """The parameters that the LLM gives when it calls the tool."""

    TEST_VALUES = "testValues"
    """A value for each parameter, to test the statement with."""

    LIMIT = "limit"
    """The most rows that the statement returns."""
