"""
The ``spec.config`` section of an LLMClient manifest.

Each subsection has a module of its own in this package, which is named after its key, e.g.
:mod:`~smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.media` for ``spec.config.media``. The
exception is ``interview``, which is only a name. All are optional but ``prompt``.
"""

from typing import ClassVar, Optional

from pydantic import Field, model_validator

from smarter.apps.core.manifest.models import AbstractSAMSpecBase
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.const import (
    MANIFEST_KIND,
)

from .actions import (
    SAMLLMClientSpecConfigActions,
)
from .agents import SAMLLMClientSpecConfigAgents
from .approval import (
    SAMLLMClientSpecConfigApproval,
)
from .authentication import (
    SAMLLMClientSpecConfigAuthentication,
)
from .compaction import SAMLLMClientSpecConfigCompaction
from .experiment import (
    SAMLLMClientSpecConfigExperiment,
)
from .feedback import (
    SAMLLMClientSpecConfigFeedback,
)
from .media import SAMLLMClientSpecConfigMedia
from .memory import SAMLLMClientSpecConfigMemory
from .profile import (
    SAMLLMClientSpecConfigProfile,
)
from .prompt import SAMLLMClientSpecConfigPrompt
from .styles import SAMLLMClientSpecConfigStyles

MODULE_IDENTIFIER = f"{MANIFEST_KIND}.spec"
"""The name of the parent section, ``spec``, in the models' error messages."""


class SAMLLMClientSpecConfig(AbstractSAMSpecBase):
    """
    The settings of an LLMClient.

    ``prompt``, which is required, configures the LLMClient. The rest is optional: ``styles`` is the look of its chat,
    ``authentication`` how it recognizes the users of the application that embeds it, and ``feedback`` how people say
    whether they like its answers, ``interview`` the survey or quiz that starts each chat, ``experiment`` an A/B
    test of its prompt settings, and ``profile`` the profiles of its visitors' tastes, learned from their likes.

    Manifests written before the split have their settings directly in ``spec.config``. Apply
    rejects them, with an error that says where each setting belongs now. See
    :meth:`smarter.apps.frontoffice.llmclient.manifest.brokers.llmclient.SAMLLMClientBroker.raise_for_unknown_keys`.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".configuration"

    prompt: SAMLLMClientSpecConfigPrompt = Field(
        ...,
        description=(
            "The LLMClient's LLM provider, model and system prompt, " "the text of its chat, and where it is published."
        ),
    )
    styles: Optional[SAMLLMClientSpecConfigStyles] = Field(
        None,
        description=(
            "The look of the LLMClient's chat, in the Smarter "
            "workbench and on every page that embeds it: its logo, background image, fonts and colors. See "
            "https://docs.smarter.sh/smarter-resources/llmclient/styles.html"
        ),
    )
    authentication: Optional[SAMLLMClientSpecConfigAuthentication] = Field(
        default=None,
        description=(
            "How the deployed LLMClient recognizes the users of "
            "the application that embeds its chat, so that each has chat sessions of their own. Without it, every "
            "chat session is anonymous."
        ),
    )
    feedback: Optional[SAMLLMClientSpecConfigFeedback] = Field(
        default=None,
        description=(
            "How the people who chat with the LLMClient say whether "
            "they like an answer. Without it, the chat doesn't ask."
        ),
    )
    interview: Optional[str] = Field(
        default=None,
        description=(
            "The name of an Interview, a survey or a quiz, that the chat "
            "holds with each person before it chats freely. Smarter asks its steps, and the LLM chats once it is over."
        ),
    )
    experiment: Optional[SAMLLMClientSpecConfigExperiment] = Field(
        default=None,
        description=(
            "An A/B test of the LLMClient: its prompt settings, the "
            "control, against variants that change some of them, side by side or split between chat sessions. "
            "Smarter reports which people liked better, and never applies the winner itself."
        ),
    )
    profile: Optional[SAMLLMClientSpecConfigProfile] = Field(
        default=None,
        description=(
            "A profile of each visitor's tastes, learned from their "
            "likes and dislikes, that the LLMClient uses to choose what it shows them next. Only visitors whose page "
            "says that they agreed to it are profiled. Without it, Smarter keeps no profiles."
        ),
    )
    memory: Optional[SAMLLMClientSpecConfigMemory] = Field(
        default=None,
        description=(
            "Facts that a visitor tells the LLMClient, which it "
            "remembers in their later chat sessions. Only visitors whose page says that they agreed to it are "
            "remembered. Without it, Smarter remembers nothing between chat sessions."
        ),
    )
    approval: Optional[SAMLLMClientSpecConfigApproval] = Field(
        default=None,
        description=(
            "Tool calls that an approver of the account must allow "
            "before they run, and who the approvers are. The prompt waits for the decision, and finishes when it "
            "comes. Without it, the account's admins approve the calls that the tools' own resources require them to."
        ),
    )

    actions: Optional[SAMLLMClientSpecConfigActions] = Field(
        default=None,
        description=(
            "Things that the LLM may do outside the chat, through the "
            "channels that the platform's operator set up, e.g. send an email to the addresses that the manifest "
            "gives. The LLM writes only what each one says. Without it, the LLM takes no actions."
        ),
    )
    agents: Optional[SAMLLMClientSpecConfigAgents] = Field(
        default=None,
        description=(
            "Other LLMClients that the LLM may ask a question, each as "
            "a tool, e.g. a department's assistant. Each answers as its owner, with its own tools, guardrails and "
            "budgets, and is charged for its answer. Without it, the LLM asks no other LLMClient."
        ),
    )
    media: Optional[SAMLLMClientSpecConfigMedia] = Field(
        default=None,
        description=(
            "Images, speech, transcription and attachments: lets the LLM create "
            "or edit an image and read a text aloud, and adds a microphone and file attachments to the chat. The manifest "
            "chooses each one's settings. Without it, the LLM makes no media, and the chat takes no recordings or files."
        ),
    )
    compaction: Optional[SAMLLMClientSpecConfigCompaction] = Field(
        default=None,
        description=(
            "How a long conversation is kept within what the LLM "
            "may read: the results of old tool calls are cleared, then the older turns are summarized, and the "
            "requests send the summary in their place, with the latest turns word for word. Without it, compaction "
            "is on, with its defaults and the platform's budget of tokens."
        ),
    )

    @model_validator(mode="after")
    def validate_profile_needs_feedback(self) -> "SAMLLMClientSpecConfig":
        """
        Reject a profile if the chat doesn't accept likes and dislikes, from which the profile is learned.

        :returns: The section, unchanged.
        :raises ValueError: If ``profile.enabled`` is true, but neither ``feedback.buttons`` nor ``feedback.swipe`` is.
        """
        profile = self.config_profile_enabled()
        if not profile:
            return self
        feedback = self.feedback
        if feedback is not None and (feedback.buttons or feedback.swipe):
            return self
        raise ValueError(
            "spec.config.profile is learned from likes and dislikes. Turn on spec.config.feedback.buttons or "
            "spec.config.feedback.swipe, or turn off spec.config.profile.enabled."
        )

    def config_profile_enabled(self) -> bool:
        """
        Return whether the manifest turns profiles on.

        :returns: True if ``spec.config.profile.enabled`` is true.
        """
        if self.profile is None:
            return False
        return self.profile.enabled
