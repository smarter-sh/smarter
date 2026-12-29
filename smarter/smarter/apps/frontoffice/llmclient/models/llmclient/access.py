"""The part of the LLMClient model that controls access to it: its visibility, authentication and permitted actions."""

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
    """
    The LLMClient's visibility, the authentication of its callers and end users, and what its LLM may do.

    An *end user* is a user of the application that embeds the LLMClient's chat, who has no Smarter account.

    The settings with several values, e.g. :attr:`approval`, are stored as the JSON of the corresponding section of the
    manifest. Each has a method, e.g. :meth:`approval_settings`, that returns it as the manifest's Pydantic model.
    """

    # pylint: disable=C0115
    class Meta:
        abstract = True

    class AuthenticationModes(models.TextChoices):
        """
        Whether the end user of a chat session must be authenticated.

        See :mod:`smarter.apps.frontoffice.llmclient.end_users`.
        """

        ANONYMOUS = "anonymous", "Anonymous"
        """Every session is anonymous.

        An end user's token is ignored.
        """

        OPTIONAL = "optional", "Optional"
        """A session belongs to an end user if its requests have a token, and is anonymous otherwise."""

        REQUIRED = "required", "Required"
        """Every request needs an end user's token, except those that a Smarter user sends to the platform's own API."""

    #: Whether only the platform's own staff may read and use the LLMClient, e.g. ``smarter_sysadmin``, whose MCPClient
    #: reads the platform's logs and its users' accounts. See
    #: :func:`~smarter.apps.core.account.membership.is_platform_staff` and :meth:`restrict_readable`.
    #: Example: True
    staff_only = models.BooleanField(default=False)

    #: Whether a chat session may have, or must have, an authenticated end user: a user of the application that embeds
    #: the chat, which identifies them with a signed token. See :mod:`smarter.apps.frontoffice.llmclient.end_users`.
    #: Example: "optional"
    authentication_mode = models.CharField(
        max_length=16, choices=AuthenticationModes, default=AuthenticationModes.ANONYMOUS
    )

    #: The Secret with which the application signs its users' tokens, unless an identity provider issues them.
    authentication_secret = models.ForeignKey(Secret, on_delete=models.SET_NULL, blank=True, null=True)

    #: The url of the identity provider that issues the users' tokens, instead of a Secret.
    #: Example: "https://login.example.com/"
    authentication_issuer = models.URLField(max_length=255, default="", blank=True)

    #: The audience that the users' tokens must name.
    #: Example: "my-application"
    authentication_audience = models.CharField(max_length=255, default="", blank=True)

    #: The tool calls that require approval, and who may approve them: the manifest's ``spec.config.approval`` as JSON,
    #: or null for the defaults. Read it with :meth:`approval_settings`. See
    #: :mod:`smarter.apps.backoffice.llmtool.approvals`.
    approval = models.JSONField(null=True, blank=True, default=None, encoder=json.SmarterJSONEncoder)

    #: The actions that the LLM may take outside the chat, e.g. sending an email: the manifest's ``spec.config.actions``
    #: as JSON, or null for none. Read it with :meth:`actions_settings`. See
    #: :mod:`smarter.apps.backoffice.llmtool.actions`.
    actions = models.JSONField(null=True, blank=True, default=None, encoder=json.SmarterJSONEncoder)

    #: The maximum number of questions that the LLM may ask its agents in one conversation: the manifest's
    #: ``spec.config.agents.maxPerConversation``, or null if the manifest lists no agents. The agents are
    #: :class:`~smarter.apps.frontoffice.llmclient.models.LLMClientAgent` rows. See
    #: :mod:`smarter.apps.backoffice.llmtool.agents`.
    #: Example: 3
    agents_max_per_conversation = models.PositiveSmallIntegerField(null=True, blank=True, default=None)

    #: The settings of images, speech, transcription and attachments: the manifest's ``spec.config.media`` as JSON, or
    #: null for none. Read it with :meth:`media_settings`. See :mod:`smarter.apps.backoffice.llmtool.media`.
    media = models.JSONField(null=True, blank=True, default=None, encoder=json.SmarterJSONEncoder)

    def media_settings(self) -> Optional["SAMLLMClientSpecConfigMedia"]:
        """
        Return the settings of images, speech, transcription and attachments, as the manifest's model.

        :returns: The settings, or None if the manifest has no ``spec.config.media``.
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
        Return the settings of the compaction of long conversations, as the manifest's model.

        :returns: The settings, or None if the manifest has no ``spec.config.compaction``, or its saved settings are no
            longer valid, which is logged as an error. The defaults apply in both cases.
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
        Return whether a tool of the LLMClient's MCPClients or Extensions can receive the end user's id.

        The harness checks this before it shares a cached answer among users.

        :returns: True if an active MCPClient sends the end user's id to its server, or the LLMClient has an Extension,
            whose tools can read the id.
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
        Return the settings of the actions that the LLM may take outside the chat, as the manifest's model.

        :returns: The settings, or None if the LLM may take no actions.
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
        Return the settings of the tool calls that require approval, as the manifest's model.

        :returns: The settings, or the model's defaults if the manifest has no ``spec.config.approval``.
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
        Remove other users' private LLMClients, and the staff-only ones unless the user is one of the platform's staff.

        :meth:`~smarter.apps.core.account.models.metadata_with_ownership.SmarterQuerySetWithPermissions.with_read_permission_for`
        calls it last, so that a staff-only LLMClient, e.g. ``smarter_sysadmin``, appears in no list, workbench or API
        of any other user, even a superuser of another account.

        **Side effects:** one database query, by :func:`~smarter.apps.core.account.membership.is_platform_staff`.

        :param queryset: The LLMClients that the user may read according to their accounts.
        :param user: The user.
        :returns: The LLMClients that remain. A superuser keeps other users' private LLMClients.
        """
        visible = super().restrict_readable(queryset, user)
        if is_platform_staff(user):
            return visible
        return visible.exclude(staff_only=True)

    def is_hidden_from(self, user: Optional[object]) -> bool:
        """
        Return whether the LLMClient must appear not to exist to a user who asks to chat with it.

        This applies to:

        - a staff-only LLMClient, unless the user is a member of the platform's staff;
        - a private LLMClient that isn't deployed, unless the user may read it.

        A deployed private LLMClient isn't hidden, because ``sharing`` controls who sees the LLMClient as a resource,
        not who chats with it.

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
        Whether callers of the deployed LLMClient must authenticate.

        It is computed once per instance.

        :returns: True if at least one active API key is attached to the LLMClient.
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
