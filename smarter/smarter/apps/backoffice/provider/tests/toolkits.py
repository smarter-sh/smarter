"""Stand-ins for the toolkits of a harness, for the tests of its tool calls."""

import functools
from unittest.mock import MagicMock

TOOLKIT_METHODS = ("owns", "display_name", "budget_resource", "answer", "cacheable")
"""The methods of the toolkit protocol, :class:`~smarter.apps.backoffice.llmtool.toolkit.Toolkit`."""


def toolkit_stand_in(toolkit_class: type) -> MagicMock:
    """
    Return a stand-in for a toolkit, whose protocol methods are the real class's, run on the stand-in.

    A test sets the attributes and methods that the real methods read, e.g. ``is_mcp_function`` and ``functions`` of
    an MCPToolkit, and the harness then asks the stand-in exactly what it asks a real toolkit.

    :param toolkit_class: The toolkit's class, e.g. MCPToolkit.
    :returns: The stand-in.
    """
    toolkit = MagicMock()
    for name in TOOLKIT_METHODS:
        method = getattr(toolkit_class, name)
        # functools.partial(method, toolkit) is the method with its first parameter, self, set to the
        # stand-in, so toolkit.owns(name) runs toolkit_class.owns(toolkit, name).
        setattr(toolkit, name, functools.partial(method, toolkit))
    return toolkit
