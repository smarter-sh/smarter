"""
The LLMClient list of the web console: its page, and the api that the page calls.

The list belongs to the prompt app because it opens the Prompt Engineer's Workbench, whose pages are under the same
path, ``/workbench/``.
"""

from .api import (
    PromptListApiCloneView,
    PromptListApiDeleteView,
    PromptListApiRenameView,
    PromptListApiView,
)
from .view import PromptListView

__all__ = [
    "PromptListView",
    "PromptListApiView",
    "PromptListApiCloneView",
    "PromptListApiDeleteView",
    "PromptListApiRenameView",
]
