"""Views for the prompt app."""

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
