"""
The keys of an ApiPlugin manifest.

The brokers, the plugin and the tests use them instead of writing the keys as text.
"""

from smarter.lib.manifest.enum import SmarterEnumAbstract


class SAMApiPluginSpecApiData(SmarterEnumAbstract):
    """The keys of ``spec.apiData`` in an ApiPlugin manifest."""

    ENDPOINT = "endpoint"
    """The request's path, added to the connection's base url."""

    PARAMETERS = "parameters"
    """The parameters that the LLM gives when it calls the tool."""

    HEADERS = "headers"
    """The request's HTTP headers."""

    BODY = "body"
    """The request's body."""

    TEST_VALUES = "test_values"
    """A value for each parameter, to test the request with."""

    LIMIT = "limit"
    """The most rows of the response that are returned."""
