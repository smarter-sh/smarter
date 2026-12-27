"""Enumeration classes for the manifest models."""

from smarter.lib.manifest.enum import SmarterEnumAbstract


class SAMSqlPluginSpecSqlData(SmarterEnumAbstract):
    """The keys of ``spec.sqlData`` in a SqlPlugin manifest."""

    SQL_QUERY = "sqlQuery"
    ACCESS = "access"
    PARAMETERS = "parameters"
    TEST_VALUES = "testValues"
    LIMIT = "limit"
