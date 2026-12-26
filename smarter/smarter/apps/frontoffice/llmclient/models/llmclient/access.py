"""Who may see an LLMClient, who may chat with it, and how it recognizes them."""

from functools import cached_property
from typing import TYPE_CHECKING, Optional, cast

from django.db import models
from pydantic import ValidationError

from smarter.apps.core.account.membership import is_platform_staff
from smarter.apps.core.account.models import (
    SmarterQuerySetWithPermissions,
    User,
)
from smarter.apps.core.secret.models import Secret
from smarter.lib import json, logging
from smarter.lib.django.waffle.switches import SmarterWaffleSwitches

from .hosts import LLMClientHosts

if TYPE_CHECKING:
    from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.actions import (
        SAMLLMClientSpecConfigActions,
    )
    from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.approval import (
        SAMLLMClientSpecConfigApproval,
    )
    from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.compaction import (
        SAMLLMClientSpecConfigCompaction,
    )
    from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.media import (
        SAMLLMClientSpecConfigMedia,
    )

    from . import LLMClient

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.LLM_CLIENT_LOGGING])


class LLMClientAccess(LLMClientHosts):
    """The LLMClient's visibility, its api keys' requirement, and the settings that recognize its users."""

    # pylint: disable=C0115
    class Meta:
        abstract = True

    class AuthenticationModes(models.TextChoices):
        """
        Whether the LLMClient's chat sessions have known users.

        See :mod:`smarter.apps.frontoffice.llmclient.end_users`.
        """

        ANONYMOUS = "anonymous", "Anonymous"
        OPTIONAL = "optional", "Optional"
        REQUIRED = "required", "Required"

    #: Whether only the platform's own staff may see and use the LLMClient, e.g. ``smarter_sysadmin``,
    #: whose MCPClient reads the platform's logs and its users' accounts. See
    #: :func:`~smarter.apps.core.account.membership.is_platform_staff` and :meth:`restrict_readable`.
    #: Example: True
    staff_only = models.BooleanField(default=False)

    #: Whether a chat session may have, or must have, a known user: a user of the application that embeds the
    #: chat, which identifies them with a signed token. See :mod:`smarter.apps.frontoffice.llmclient.end_users`.
    #: Example: "optional"
    authentication_mode = models.CharField(
        max_length=16, choices=AuthenticationModes, default=AuthenticationModes.ANONYMOUS
    )

    #: The Secret that the application signs its users' tokens with. Without it, no such token is valid.
    authentication_secret = models.ForeignKey(Secret, on_delete=models.SET_NULL, blank=True, null=True)

    #: The url of the identity provider that issues the users' tokens, instead of a Secret.
    #: Example: "https://login.example.com/"
    authentication_issuer = models.URLField(max_length=255, default="", blank=True)

    #: The audience that the users' tokens must name.
    #: Example: "my-application"
    authentication_audience = models.CharField(max_length=255, default="", blank=True)

    #: The tool calls that an approver must allow before they run, and who approves them: the manifest's
    #: ``spec.config.approval`` as JSON, or null for the defaults. Read it with :meth:`approval_settings`. See
    #: :mod:`smarter.apps.backoffice.llmtool.approvals`.
    approval = models.JSONField(null=True, blank=True, default=None, encoder=json.SmarterJSONEncoder)

    #: The things that the LLM may do outside the chat, e.g. send an email: the manifest's ``spec.config.actions`` as
    #: JSON, or null for none. Read it with :meth:`actions_settings`. See :mod:`smarter.apps.backoffice.llmtool.actions`.
    actions = models.JSONField(null=True, blank=True, default=None, encoder=json.SmarterJSONEncoder)

    #: How many questions the LLM may ask other LLMClients in one conversation: the manifest's
    #: ``spec.config.agents.maxPerConversation``, or null when the manifest lists no agents. The agents themselves
    #: are :class:`~smarter.apps.frontoffice.llmclient.models.LLMClientAgent` rows. See
    #: :mod:`smarter.apps.backoffice.llmtool.agents`.
    #: Example: 3
    agents_max_per_conversation = models.PositiveSmallIntegerField(null=True, blank=True, default=None)

    #: Images, speech and transcription: the manifest's ``spec.config.media`` as JSON, or null for none. Read it
    #: with :meth:`media_settings`. See :mod:`smarter.apps.backoffice.llmtool.media`.
    media = models.JSONField(null=True, blank=True, default=None, encoder=json.SmarterJSONEncoder)

    def media_settings(self) -> Optional["SAMLLMClientSpecConfigMedia"]:
        """
        Return the LLMClient's media settings, as the manifest's model.

        :returns: The settings, or None when the LLMClient makes no media.
        """
        # imported here, so that loading the models doesn't load the manifest's package.
        # pylint: disable=import-outside-toplevel
        from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.media import (
            SAMLLMClientSpecConfigMedia,
        )

        if not self.media:
            return None
        settings = SAMLLMClientSpecConfigMedia.model_validate(self.media)
        return settings

    #: How a long conversation is compacted: the manifest's ``spec.config.compaction`` as JSON, or null for the
    #: defaults, with which compaction is on. Read it with :meth:`compaction_settings`. See
    #: :mod:`smarter.apps.backoffice.harness.base.compaction`.
    compaction = models.JSONField(null=True, blank=True, default=None, encoder=json.SmarterJSONEncoder)

    def compaction_settings(self) -> Optional["SAMLLMClientSpecConfigCompaction"]:
        """
        Return the LLMClient's compaction settings, as the manifest's model.

        :returns: The settings, or None when the manifest has no ``spec.config.compaction``, and the defaults apply.
        """
        # imported here, so that loading the models doesn't load the manifest's package.
        # pylint: disable=import-outside-toplevel
        from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.compaction import (
            SAMLLMClientSpecConfigCompaction,
        )

        if not self.compaction:
            return None
        try:
            settings = SAMLLMClientSpecConfigCompaction.model_validate(self.compaction)
        except ValidationError as e:
            # a setting that an older release saved, and this one refuses, must never fail a prompt.
            logger.error(
                "LLMClient %s has %s invalid compaction settings: the defaults apply", self.pk, e.error_count()
            )
            return None
        return settings

    def tools_receive_end_user(self) -> bool:
        """
        Return whether a tool of the LLMClient's MCPClients or Extensions may receive the signed-in user's id.

        The harness asks it before it shares a cached answer among users.

        :returns: True if an MCPClient sends the user's id to its server, or the LLMClient has an Extension, whose
            tools can read it.
        """
        # imported here, because the link models import this one.
        # pylint: disable=import-outside-toplevel
        from smarter.apps.frontoffice.llmclient.models import (
            LLMClientExtensions,
            LLMClientMCPClients,
        )

        llmclient = cast("LLMClient", self)
        for mcpclient in LLMClientMCPClients.mcpclients_for(llmclient):
            if mcpclient.send_user_id:
                return True
        has_extensions = bool(LLMClientExtensions.extensions_for(llmclient))
        return has_extensions

    def actions_settings(self) -> Optional["SAMLLMClientSpecConfigActions"]:
        """
        Return the LLMClient's actions settings, as the manifest's model.

        :returns: The settings, or None when the LLM takes no actions.
        """
        # imported here, so that loading the models doesn't load the manifest's package.
        # pylint: disable=import-outside-toplevel
        from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.actions import (
            SAMLLMClientSpecConfigActions,
        )

        if not self.actions:
            return None
        settings = SAMLLMClientSpecConfigActions.model_validate(self.actions)
        return settings

    def approval_settings(self) -> "SAMLLMClientSpecConfigApproval":
        """
        Return the LLMClient's approval settings, as the manifest's model.

        :returns: The settings, or the defaults, for an LLMClient whose manifest has none: no tools of its own, the
            account's admins, and requests that expire after a day.
        """
        # imported here, so that loading the models doesn't load the manifest's package.
        # pylint: disable=import-outside-toplevel
        from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.approval import (
            SAMLLMClientSpecConfigApproval,
        )

        if not self.approval:
            return SAMLLMClientSpecConfigApproval()
        settings = SAMLLMClientSpecConfigApproval.model_validate(self.approval)
        return settings

    @classmethod
    def restrict_readable(
        cls, queryset: "SmarterQuerySetWithPermissions[LLMClient]", user: User
    ) -> "SmarterQuerySetWithPermissions[LLMClient]":
        """
        Hide other users' private LLMClients, and the staff-only ones from all but the platform's staff.

        Called last by
        :meth:`~smarter.apps.core.account.models.metadata_with_ownership.SmarterQuerySetWithPermissions.with_read_permission_for`,
        so that a staff-only LLMClient, e.g. ``smarter_sysadmin``, is in no list, workbench or api
        of anyone else, even a superuser of another account.

        **Side effects:** one database query, by
        :func:`~smarter.apps.core.account.membership.is_platform_staff`.

        :param queryset: The LLMClients that the user's account and the Smarter account let them read.
        :param user: The user.
        :returns: The queryset, without the staff-only LLMClients unless the user is one of the
            platform's staff, and without other users' private LLMClients unless the user is a superuser.
        """
        visible = super().restrict_readable(queryset, user)
        if is_platform_staff(user):
            return visible
        return visible.exclude(staff_only=True)

    def is_hidden_from(self, user: Optional[object]) -> bool:
        """
        Return whether a user who asks to chat with the LLMClient is told that it doesn't exist.

        That is so for a staff-only LLMClient, unless the user is one of the platform's staff, and for a
        private one that isn't deployed, and that the user may not read. A deployed private LLMClient
        answers at its own url whoever may use that url, because ``sharing`` is about who sees the LLMClient
        as a resource, not who chats with it.

        **Side effects:** database queries, unless the LLMClient is shared, deployed or the user's own.

        :param user: The user who sent the request, or an anonymous user.
        :returns: True if the LLMClient is hidden from the user.
        """
        if self.staff_only and not is_platform_staff(user):
            return True
        if self.sharing == self.SharingChoices.SHARED:
            return False
        if self.deployed:
            return False
        if not isinstance(user, User):
            return True
        if self.user_profile.user_id == user.pk:  # type: ignore[attr-defined]
            return False
        readable = type(self).objects.filter(pk=self.pk).with_read_permission_for(user)  # type: ignore[attr-defined]
        return not readable.exists()

    @cached_property
    def is_authentication_required(self) -> bool:
        """
        Determines if authentication is required to access the LLMClient.

        :returns: ``True`` if authentication is required, otherwise ``False``.
        :rtype: bool
        """
        # pylint: disable=C0415
        from smarter.apps.frontoffice.llmclient.models.llmclient_api_key import (
            LLMClientAPIKey,
        )

        llmclientapikeys = LLMClientAPIKey.get_cached_objects(llmclient=cast("LLMClient", self))
        if llmclientapikeys.filter(api_key__is_active=True).exists():
            return True
        return False


__all__ = ["LLMClientAccess"]
