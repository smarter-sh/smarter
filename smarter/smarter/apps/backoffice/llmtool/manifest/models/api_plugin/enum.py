"""Enumeration classes for the manifest models."""

from smarter.lib.manifest.enum import SmarterEnumAbstract


class SAMApiPluginSpecApiData(SmarterEnumAbstract):
    """The keys of ``spec.apiData`` in an ApiPlugin manifest."""

    ENDPOINT = "endpoint"
    PARAMETERS = "parameters"
    HEADERS = "headers"
    BODY = "body"
    TEST_VALUES = "test_values"
    LIMIT = "limit"
