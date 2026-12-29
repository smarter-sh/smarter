"""
The views of an LLMClient's chat and of its Prompt Engineer's Workbench.

The chat's apis, on a deployed LLMClient's host and under ``/api/v1/llm-clients/<hashed_id>/``:

- :class:`PromptConfigView`: the chat's configuration and history.
- :class:`PromptFeedbackView`: votes on the LLM's messages.
- :class:`PromptAttachmentView`: files that the person attaches.
- :class:`PromptTranscriptionView`: recordings from the chat's microphone.

The workbench's pages, and the endpoints of its tabs:

- :class:`PromptWorkbenchView` and :class:`LLMClientDetailView`: the pages, which the single-page console renders.
- :class:`LLMClientManifestEditorView`, :class:`LLMClientArchitectureView` and :class:`LLMClientDeploymentView`: the
  Manifest, Architecture and Deployment tabs. The three ``LLMClientDeploymentApiKey...`` views manage the LLMClient's
  API key in the last.
- :class:`PromptSandboxView`: the base url of the sandbox, which serves nothing itself.
"""

from .prompt_architecture_view import LLMClientArchitectureView
from .prompt_attachment_view import PromptAttachmentView
from .prompt_config_view import PromptConfigView
from .prompt_deployment_view import (
    LLMClientDeploymentApiKeyAttachView,
    LLMClientDeploymentApiKeyCreateView,
    LLMClientDeploymentApiKeyDetachView,
    LLMClientDeploymentView,
)
from .prompt_feedback_view import PromptFeedbackView
from .prompt_manifest_view import LLMClientDetailView, LLMClientManifestEditorView
from .prompt_sandbox_view import PromptSandboxView
from .prompt_transcription_view import PromptTranscriptionView
from .prompt_workbench_view import PromptWorkbenchView, SmarterPromptSession

__all__ = [
    "PromptAttachmentView",
    "PromptConfigView",
    "PromptFeedbackView",
    "PromptTranscriptionView",
    "PromptWorkbenchView",
    "LLMClientArchitectureView",
    "LLMClientDetailView",
    "LLMClientDeploymentApiKeyAttachView",
    "LLMClientDeploymentApiKeyCreateView",
    "LLMClientDeploymentApiKeyDetachView",
    "LLMClientDeploymentView",
    "LLMClientManifestEditorView",
    "PromptSandboxView",
    "SmarterPromptSession",
]
