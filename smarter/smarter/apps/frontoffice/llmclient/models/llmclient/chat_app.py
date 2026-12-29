"""The part of the LLMClient model that configures its chat: its content, its appearance, and how it treats visitors."""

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
    """
    The content, styles, feedback controls and allowed origins of the chat, and what it records about visitors.

    Smarter Chat reads most of these settings from the LLMClient's configuration API.
    """

    # pylint: disable=C0115
    class Meta:
        abstract = True

    #: The name of the application, which the chat displays.
    #: Example: "Stackademy Support Bot"
    app_name = models.CharField(default="llmclient", max_length=255, blank=True, null=True)

    #: The name of the assistant, which the chat displays beside its answers.
    #: Example: "Stan"
    app_assistant = models.CharField(default="Smarter", max_length=255, blank=True, null=True)

    #: The message with which the chat greets a visitor.
    #: Example: "Welcome to Stackademy!"
    app_welcome_message = models.CharField(default="Welcome to the llmclient!", max_length=255, blank=True, null=True)

    #: The prompts that the chat suggests at the start of a conversation.
    #: Example: ["What AI courses do you offer?", "Is your program free?"]
    app_example_prompts = models.JSONField(
        default=list,
        blank=True,
        null=True,
        encoder=json.SmarterJSONEncoder,
    )

    #: The text that the message box displays while it is empty.
    #: Example: "Ask me anything about Stackademy..."
    app_placeholder = models.CharField(default="Type something here...", max_length=255, blank=True, null=True)

    #: The url of a page about the LLMClient, for clients that display a link to one.
    #: Example: "https://smarter.sh"
    app_info_url = models.URLField(default="https://smarter.sh", blank=True, null=True)

    #: Whether the LLMClient accepts file attachments, for clients that read this setting. Smarter Chat reads
    #: ``spec.config.media.attachments`` instead.
    #: Example: True
    app_file_attachment = models.BooleanField(default=True, blank=True, null=True)

    #: The appearance of the chat: the manifest's ``spec.config.styles``, with its camelCase keys, and without the
    #: settings that the manifest omits. It is validated by
    #: :class:`~smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.styles.SAMLLMClientSpecConfigStyles`.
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

    #: Whether the chat displays a like and a dislike button beneath each of the LLM's messages. See
    #: :class:`~smarter.apps.backoffice.prompt.models.Feedback`.
    feedback_buttons = models.BooleanField(default=False)

    #: Whether a visitor can like one of the LLM's messages by dragging it to the right, and dislike it by dragging it
    #: to the left.
    feedback_swipe = models.BooleanField(default=False)

    #: The survey or quiz that the chat conducts with each visitor before the open conversation, or null. See
    #: :mod:`smarter.apps.frontoffice.interview.engine`.
    interview = models.ForeignKey(
        "interview.Interview", on_delete=models.PROTECT, null=True, blank=True, related_name="llmclients"
    )

    #: The LLMClient's A/B test: the manifest's ``spec.config.experiment`` as JSON, or null if it has none. Read it with
    #: :meth:`experiment_settings`. See
    #: :mod:`smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.experiment`.
    experiment = models.JSONField(null=True, blank=True, default=None, encoder=json.SmarterJSONEncoder)

    def experiment_settings(self) -> Optional["SAMLLMClientSpecConfigExperiment"]:
        """
        Return the settings of the LLMClient's A/B test, as the manifest's model.

        :returns: The settings, or None if the LLMClient has no A/B test.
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

    #: The settings of the visitor profiles: the manifest's ``spec.config.profile`` as JSON, or null if it has none.
    #: Read them with :meth:`profile_settings`. See :mod:`smarter.apps.backoffice.visitor.visitors`.
    profile = models.JSONField(null=True, blank=True, default=None, encoder=json.SmarterJSONEncoder)

    def profile_settings(self) -> Optional["SAMLLMClientSpecConfigProfile"]:
        """
        Return the settings of the visitor profiles, as the manifest's model.

        :returns: The settings, or None if the manifest has no ``spec.config.profile``.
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
        """
        Whether the LLMClient creates profiles of the visitors who consent to it.

        See :mod:`smarter.apps.backoffice.visitor.visitors`.

        :returns: True if the manifest has a ``spec.config.profile`` that is enabled.
        """
        settings = self.profile_settings()
        if settings is None:
            return False
        return settings.enabled

    #: The settings of the facts that the LLMClient remembers about its visitors: the manifest's ``spec.config.memory``
    #: as JSON, or null if it has none. Read them with :meth:`memory_settings`. See
    #: :mod:`smarter.apps.backoffice.visitor.memories`.
    memory = models.JSONField(null=True, blank=True, default=None, encoder=json.SmarterJSONEncoder)

    def memory_settings(self) -> Optional["SAMLLMClientSpecConfigMemory"]:
        """
        Return the settings of the LLMClient's memory of its visitors, as the manifest's model.

        :returns: The settings, or None if the manifest has no ``spec.config.memory``.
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
        """
        Whether the LLMClient remembers facts about the visitors who consent to it.

        See :mod:`smarter.apps.backoffice.visitor.memories`.

        :returns: True if the manifest has a ``spec.config.memory`` that is enabled.
        """
        settings = self.memory_settings()
        if settings is None:
            return False
        return settings.enabled

    @property
    def keeps_visitors(self) -> bool:
        """
        Whether the LLMClient records any information about consenting visitors: a profile, or remembered facts.

        A :class:`~smarter.apps.backoffice.visitor.models.Visitor` row exists only for such an LLMClient.

        :returns: True if :attr:`profiles_visitors` or :attr:`remembers_visitors` is True.
        """
        if self.profiles_visitors:
            return True
        return self.remembers_visitors


__all__ = ["LLMClientChatApp"]
