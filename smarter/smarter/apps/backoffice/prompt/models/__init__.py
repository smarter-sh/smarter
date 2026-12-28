"""
The models of the prompt app: a chat session with an LLMClient, and everything recorded about it.

:class:`Prompt` is the chat session, and every other model belongs to one:

- :class:`PromptMessage`: the messages of its thread.
- :class:`PromptToolCall` and :class:`PromptPluginUsage`: the tools and the plugins that answered it.
- :class:`PromptMedia`: its images, recordings and documents.
- :class:`ContentChoice` and :class:`ContentChoiceAnswer`: the questions it asked, and the person's answers.
- :class:`Feedback`: the person's votes on the LLM's messages.
- :class:`FileEvent`: the library files that it showed, and that were opened.
- :class:`ExperimentAssignment`: the variant of an A/B test that answers it.

Deleting a Prompt deletes all of them. :class:`PromptHelper` is not a model: it finds or creates the Prompt of a
request.
"""

from .content_choice import ContentChoice, ContentChoiceAnswer
from .experiment_assignment import ExperimentAssignment
from .feedback import Feedback
from .file_event import FileEvent
from .prompt import Prompt
from .prompt_helper import PromptHelper
from .prompt_media import PromptMedia
from .prompt_message import PromptMessage
from .prompt_plugin_usage import PromptPluginUsage
from .prompt_tool_call import PromptToolCall

__all__ = [
    "ContentChoice",
    "ContentChoiceAnswer",
    "ExperimentAssignment",
    "Feedback",
    "FileEvent",
    "Prompt",
    "PromptHelper",
    "PromptMedia",
    "PromptPluginUsage",
    "PromptToolCall",
    "PromptMessage",
]
