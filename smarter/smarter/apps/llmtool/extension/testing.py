"""
The Extension test helpers, at the import path that extensions published before the apps were grouped use.

They are those of :mod:`smarter.apps.backoffice.llmtool.extension.testing`. See
:mod:`smarter.apps.llmtool`.
"""

from smarter.apps.backoffice.llmtool.extension.testing import (
    TestSettings,
    call_tool,
    tool_context,
)

__all__ = ["TestSettings", "call_tool", "tool_context"]
