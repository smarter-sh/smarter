"""
The Extension api, at the import path that extensions published before the apps were grouped use.

The classes are those of :mod:`smarter.apps.backoffice.llmtool.extension`, the same objects, so an
extension that imports them from here works exactly as one that imports them from there. See
:mod:`smarter.apps.llmtool`.
"""

from smarter.apps.backoffice.llmtool.extension import (
    ExtensionCaller,
    ExtensionContext,
    ExtensionToolError,
    SmarterExtensionTool,
)

__all__ = [
    "ExtensionCaller",
    "ExtensionContext",
    "ExtensionToolError",
    "SmarterExtensionTool",
]
