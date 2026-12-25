"""Enumeration classes for the manifest models."""

from smarter.lib.manifest.enum import SmarterEnumAbstract


class SAMSqlPluginSpecSqlData(SmarterEnumAbstract):
    """Spec.apiData."""

    SQL_QUERY = "sqlQuery"
    ACCESS = "access"
    PARAMETERS = "parameters"
    TEST_VALUES = "testValues"
    LIMIT = "limit"
