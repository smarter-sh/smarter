"""The look and behavior of an LLMClient's chat: what Smarter Chat displays, and which web pages may embed it."""

from typing import TYPE_CHECKING, Optional

from django.db import models

from smarter.apps.core.account.models import MetaDataWithOwnershipModel
from smarter.lib import json

if TYPE_CHECKING:
    from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.experiment import (
        SAMLLMClientSpecConfigExperiment,
    )
    from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.memory import (
        SAMLLMClientSpecConfigMemory,
    )
    from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.profile import (
        SAMLLMClientSpecConfigProfile,
    )


class LLMClientChatApp(MetaDataWithOwnershipModel):
    """The LLMClient's texts, styles and file attachments, how it takes feedback, and the origins of the pages that embed it."""

    # pylint: disable=C0115
    class Meta:
        abstract = True

    #: The LLMClient UI configuration fields. Appears in the title bar of the Smarter React LLMClient component.
    #: Example: "Stackademy Support Bot"
    app_name = models.CharField(default="llmclient", max_length=255, blank=True, null=True)

    #: The LLMClient UI configuration fields. Appears in the text input area placeholder.
    #: Example: "Stan"
    app_assistant = models.CharField(default="Smarter", max_length=255, blank=True, null=True)

    #: The LLMClient UI configuration fields. Appears in the welcome message area of the Smarter React LLMClient component.
    #: Example: "Welcome to Stackademy!"
    app_welcome_message = models.CharField(default="Welcome to the llmclient!", max_length=255, blank=True, null=True)

    #: The LLMClient UI configuration fields. Example prompts shown to the user in the Smarter React LLMClient component.
    #: Example: ["What AI courses do you offer?", "Is your program free?"]
    app_example_prompts = models.JSONField(
        default=list,
        blank=True,
        null=True,
        encoder=json.SmarterJSONEncoder,
    )

    #: The LLMClient UI configuration fields. Placeholder text in the prompt input area.
    #: Example: "Ask me anything about Stackademy..."
    app_placeholder = models.CharField(default="Type something here...", max_length=255, blank=True, null=True)

    #: The LLMClient UI configuration fields. URL to the app information button in the top-right
    #: of the Smarter React LLMClient component.
    #: Example: "https://smarter.sh"
    app_info_url = models.URLField(default="https://smarter.sh", blank=True, null=True)

    #: The LLMClient UI configuration fields. Enables or disables file attachment feature in the Smarter React LLMClient component.
    #: Example: True
    app_file_attachment = models.BooleanField(default=True, blank=True, null=True)

    #: The look of the LLMClient's chat: its manifest's ``spec.config.styles``, validated by
    #: :class:`~smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.styles.SAMLLMClientSpecConfigStyles`,
    #: with its camelCase keys, and without the settings that the manifest leaves out.
    #: Example: {"appLogoUrl": "https://cdn.smarter.sh/images/logo/smarter-crop.png",
    #: "conversationHeader": {"backgroundColor": "#1b1f3b"}}
    styles = models.JSONField(
        default=dict,
        blank=True,
        null=True,
        encoder=json.SmarterJSONEncoder,
    )

    #: The origins of the web pages that may call the LLMClient from a browser, with the @smarter.sh/ui-chat
    #: React component, in addition to those that the platform's CORS settings allow. See
    #: :mod:`smarter.apps.frontoffice.llmclient.cors`.
    #: Example: ["https://www.example.com"]
    allowed_origins = models.JSONField(
        default=list,
        blank=True,
        encoder=json.SmarterJSONEncoder,
    )

    #: Whether the chat shows a like and a dislike button beneath each of the LLM's messages. See
    #: :class:`~smarter.apps.backoffice.prompt.models.Feedback`.
    feedback_buttons = models.BooleanField(default=False)

    #: Whether a person can drag one of the LLM's messages to the right to like it, or to the left to dislike it.
    feedback_swipe = models.BooleanField(default=False)

    #: The survey or quiz that the chat holds with each person before it chats freely, or null. See
    #: :mod:`smarter.apps.frontoffice.interview.engine`.
    interview = models.ForeignKey(
        "interview.Interview", on_delete=models.PROTECT, null=True, blank=True, related_name="llmclients"
    )

    #: The LLMClient's A/B test, the manifest's ``spec.config.experiment`` as JSON, or null when it has none. Read it
    #: with :meth:`experiment_settings`. See :mod:`smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.experiment`.
    experiment = models.JSONField(null=True, blank=True, default=None, encoder=json.SmarterJSONEncoder)

    def experiment_settings(self) -> Optional["SAMLLMClientSpecConfigExperiment"]:
        """
        Return the LLMClient's A/B test, as the manifest's model.

        :returns: The experiment, or None when the LLMClient has none.
        """
        # imported here, so that loading the models doesn't load the manifest's package.
        # pylint: disable=import-outside-toplevel
        from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.experiment import (
            SAMLLMClientSpecConfigExperiment,
        )

        if not self.experiment:
            return None
        settings = SAMLLMClientSpecConfigExperiment.model_validate(self.experiment)
        return settings

    #: The profiles of the LLMClient's visitors, the manifest's ``spec.config.profile`` as JSON, or null when it keeps
    #: none. Read it with :meth:`profile_settings`. See :mod:`smarter.apps.backoffice.visitor.visitors`.
    profile = models.JSONField(null=True, blank=True, default=None, encoder=json.SmarterJSONEncoder)

    def profile_settings(self) -> Optional["SAMLLMClientSpecConfigProfile"]:
        """
        Return the LLMClient's profile settings, as the manifest's model.

        :returns: The settings, or None when the LLMClient keeps no profiles.
        """
        # imported here, so that loading the models doesn't load the manifest's package.
        # pylint: disable=import-outside-toplevel
        from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.profile import (
            SAMLLMClientSpecConfigProfile,
        )

        if not self.profile:
            return None
        settings = SAMLLMClientSpecConfigProfile.model_validate(self.profile)
        return settings

    @property
    def profiles_visitors(self) -> bool:
        """Whether the LLMClient profiles the visitors who agree to it: see :mod:`smarter.apps.backoffice.visitor.visitors`."""
        settings = self.profile_settings()
        if settings is None:
            return False
        return settings.enabled

    #: The facts that the LLMClient remembers about its visitors, the manifest's ``spec.config.memory`` as JSON, or null
    #: when it remembers nothing. Read it with :meth:`memory_settings`. See :mod:`smarter.apps.backoffice.visitor.memories`.
    memory = models.JSONField(null=True, blank=True, default=None, encoder=json.SmarterJSONEncoder)

    def memory_settings(self) -> Optional["SAMLLMClientSpecConfigMemory"]:
        """
        Return the LLMClient's memory settings, as the manifest's model.

        :returns: The settings, or None when the LLMClient remembers nothing.
        """
        # imported here, so that loading the models doesn't load the manifest's package.
        # pylint: disable=import-outside-toplevel
        from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.memory import (
            SAMLLMClientSpecConfigMemory,
        )

        if not self.memory:
            return None
        settings = SAMLLMClientSpecConfigMemory.model_validate(self.memory)
        return settings

    @property
    def remembers_visitors(self) -> bool:
        """Whether the LLMClient remembers facts about the visitors who agree to it: see :mod:`smarter.apps.backoffice.visitor.memories`."""
        settings = self.memory_settings()
        if settings is None:
            return False
        return settings.enabled

    @property
    def keeps_visitors(self) -> bool:
        """
        Whether the LLMClient keeps anything about the visitors who agree to it: a profile, or facts that it remembers.

        A :class:`~smarter.apps.backoffice.visitor.models.Visitor` row exists only for an LLMClient that does.
        """
        if self.profiles_visitors:
            return True
        return self.remembers_visitors


__all__ = ["LLMClientChatApp"]
