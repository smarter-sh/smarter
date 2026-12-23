# pylint: disable=no-member,no-self-argument,unused-argument,R0801
"""The settings of third-party services that the platform integrates with."""

import warnings
from typing import Annotated, List, Optional

from pydantic import BaseModel, Field, SecretStr

from smarter.common.conf.const import DEFAULT_MISSING_VALUE, THE_EMPTY_SET
from smarter.common.conf.credentials import HeldBy
from smarter.common.conf.env import is_missing_value
from smarter.common.conf.util import (
    before_field_validator,
    comma_separated,
    field_default,
)
from smarter.common.const import SmarterKubernetesPodKinds, SmarterPodCapabilities
from smarter.common.exceptions import SmarterConfigurationError


class IntegrationSettings(BaseModel):
    """The credentials of third-party services: Account Manager, GitHub, Slack, Stripe and social login."""

    account_manager_api_key: Annotated[Optional[SecretStr], HeldBy(SmarterKubernetesPodKinds.API)] = Field(
        None,
        description="The platform's key for Account Manager's subscription status api, which multitenant authentication sends as 'Authorization: Platform <key>'. Masked by pydantic SecretStr.",
        examples=["the key that Account Manager's create_platform_api_key command printed"],
        title="Account Manager API Key",
    )
    """
    The platform's key for Account Manager's subscription status api.

    A multitenant platform asks Account Manager, when a user signs in, whether the user has an
    active subscription (see :py:mod:`smarter.lib.social_core.backends.multitenant`). The key
    identifies the platform to Account Manager, which issues one per platform with its
    ``create_platform_api_key`` management command. It is sent only to Account Manager, as
    ``Authorization: Platform <key>``.

    Without a key, the platform asks without one, which Account Manager answers until its
    ``require_platform_key`` waffle switch is on.

    :type: Optional[SecretStr]
    :default: None if it is not set.
    :raises SmarterConfigurationError: If the value is not a SecretStr.
    """

    @before_field_validator("account_manager_api_key")
    def validate_account_manager_api_key(cls, v: Optional[SecretStr]) -> Optional[SecretStr]:
        """Validates the `account_manager_api_key` field.

        Args:
            v (Optional[SecretStr]): The key to validate.
        Returns:
            Optional[SecretStr]: The validated key, or None if it is missing or a placeholder.
        """
        if v in THE_EMPTY_SET:
            v = field_default(cls, "account_manager_api_key")
        if is_missing_value(v):
            return None

        if not isinstance(v, SecretStr):
            raise SmarterConfigurationError(f"account_manager_api_key of type {type(v)} is not a SecretStr")
        return v

    github_token: Annotated[
        Optional[SecretStr], HeldBy(SmarterKubernetesPodKinds.API, SmarterKubernetesPodKinds.WORKER)
    ] = Field(
        None,
        validation_alias="GITHUB_TOKEN",
        description="The platform's GitHub token, from GITHUB_TOKEN, for the GitHub REST api requests that retrieve remote SkillPlugin skills, and that open the bug reports of the platform's staff. Masked by pydantic SecretStr.",
        examples=["ghp_xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"],
        title="GitHub Token",
    )
    """
    The platform's GitHub token, from ``GITHUB_TOKEN``.

    ``GITHUB_TOKEN`` is the name that GitHub Actions and most tools use. It is used for two things:

    - **SkillPlugin skills.** A SkillPlugin whose skill is in a GitHub repository lists the skill's
      files with the GitHub git trees api. Without a token those requests are anonymous, and GitHub
      limits them to 60 per hour per client IP address, which hosts that share an address, such as
      GitHub Actions runners, reach quickly. Any token raises the limit, with no scopes: in GitHub
      Actions, the workflow's own ``GITHUB_TOKEN`` will do. See
      :py:func:`smarter.apps.backoffice.llmtool.plugin.skill.sources.github.list_github_skill_files`.
    - **Bug reports.** The MCPServer's staff-only tool ``create_bug_report`` opens a GitHub issue in a
      repository of The Smarter Project with it, when Smarter Sysadmin has diagnosed a bug and the
      staff member agrees to report it. For that, it must be a classic personal access token,
      ``ghp_...``, with the ``public_repo`` scope, and the issue is written as its owner. See
      :py:func:`smarter.apps.backoffice.mcpserver.services.github.bug_reports.create_bug_report`.

    The token is sent only to ``api.github.com``, and is never logged.

    :type: Optional[SecretStr]
    :default: None if it is not set.
    :raises SmarterConfigurationError: If the value is not a SecretStr.
    """

    @before_field_validator("github_token")
    def validate_github_token(cls, v: Optional[SecretStr]) -> Optional[SecretStr]:
        """Validates the `github_token` field.

        Args:
            v (Optional[SecretStr]): The GitHub token to validate.
        Returns:
            Optional[SecretStr]: The validated GitHub token, or None if it is missing or a placeholder.
        """
        if v in THE_EMPTY_SET:
            v = field_default(cls, "github_token")
        if is_missing_value(v):
            return None

        if not isinstance(v, SecretStr):
            raise SmarterConfigurationError(f"github_token of type {type(v)} is not a SecretStr")
        return v

    subsystem_social_auth_google_oauth2_key: Annotated[SecretStr, HeldBy(SmarterKubernetesPodKinds.API)] = Field(
        SecretStr(DEFAULT_MISSING_VALUE),
        description="The OAuth2 key for Google social authentication. Masked by pydantic SecretStr.",
        examples=["your-google-oauth2-key"],
        title="Google OAuth2 Key",
    )
    """
    The OAuth2 key for Google social authentication.

    Masked by pydantic SecretStr.
    This setting provides the OAuth2 client ID used for Google social authentication.
    It is required for enabling users to log in using their Google accounts.

    :type: SecretStr
    :default: not set, the ``SET-ME-PLEASE`` placeholder
    :raises SmarterConfigurationError: If the value is not a valid OAuth2 client ID.
    """

    @before_field_validator("subsystem_social_auth_google_oauth2_key")
    def validate_subsystem_social_auth_google_oauth2_key(cls, v: Optional[SecretStr]) -> SecretStr:
        """Validates the `social_auth_google_oauth2_key` field.

        Args:
            v (Optional[SecretStr]): The Google OAuth2 key value to validate.
        Returns:
            SecretStr: The validated Google OAuth2 key.
        """
        if str(v) in THE_EMPTY_SET and field_default(cls, "subsystem_social_auth_google_oauth2_key"):
            return field_default(cls, "subsystem_social_auth_google_oauth2_key")

        if not isinstance(v, SecretStr):
            raise SmarterConfigurationError(f"social_auth_google_oauth2_key of type {type(v)} is not a SecretStr")
        return v

    subsystem_social_auth_google_oauth2_secret: Annotated[SecretStr, HeldBy(SmarterKubernetesPodKinds.API)] = Field(
        SecretStr(DEFAULT_MISSING_VALUE),
        description="The OAuth2 secret for Google social authentication. Masked by pydantic SecretStr.",
        examples=["your-google-oauth2-secret"],
        title="Google OAuth2 Secret",
    )
    """
    The OAuth2 secret for Google social authentication.

    Masked by pydantic SecretStr.
    This setting provides the OAuth2 client secret used for Google social authentication.
    It is required for enabling users to log in using their Google accounts.

    :type: SecretStr
    :default: not set, the ``SET-ME-PLEASE`` placeholder
    :raises SmarterConfigurationError: If the value is not a valid OAuth2 client secret
    """

    @before_field_validator("subsystem_social_auth_google_oauth2_secret")
    def validate_subsystem_social_auth_google_oauth2_secret(cls, v: Optional[SecretStr]) -> SecretStr:
        """Validates the `social_auth_google_oauth2_secret` field.

        Args:
            v (Optional[SecretStr]): The Google OAuth2 secret value to validate.

        Returns:
            SecretStr: The validated Google OAuth2 secret.
        """
        if str(v) in THE_EMPTY_SET and field_default(cls, "subsystem_social_auth_google_oauth2_secret") is not None:
            return field_default(cls, "subsystem_social_auth_google_oauth2_secret")

        if not isinstance(v, SecretStr):
            raise SmarterConfigurationError(f"social_auth_google_oauth2_secret of type {type(v)} is not a SecretStr.")
        return v

    subsystem_social_auth_github_key: Annotated[SecretStr, HeldBy(SmarterKubernetesPodKinds.API)] = Field(
        SecretStr(DEFAULT_MISSING_VALUE),
        description="The OAuth2 key for GitHub social authentication. Masked by pydantic SecretStr.",
        examples=["your-github-oauth2-key"],
        title="GitHub OAuth2 Key",
    )
    """
    The OAuth2 key for GitHub social authentication.

    Masked by pydantic SecretStr.
    This setting provides the OAuth2 client ID used for GitHub social authentication.
    It is required for enabling users to log in using their GitHub accounts.

    :type: SecretStr
    :default: not set, the ``SET-ME-PLEASE`` placeholder
    :raises SmarterConfigurationError: If the value is not a valid OAuth2 client ID
    """

    @before_field_validator("subsystem_social_auth_github_key")
    def validate_subsystem_social_auth_github_key(cls, v: Optional[SecretStr]) -> SecretStr:
        """Validates the `social_auth_github_key` field.

        Args:
            v (Optional[SecretStr]): The GitHub OAuth2 key value to validate.
        Returns:
            SecretStr: The validated GitHub OAuth2 key.
        """
        if str(v) in THE_EMPTY_SET and field_default(cls, "subsystem_social_auth_github_key") is not None:
            return field_default(cls, "subsystem_social_auth_github_key")

        if not isinstance(v, SecretStr):
            raise SmarterConfigurationError(f"social_auth_github_key of type {type(v)} is not a SecretStr")

        return v

    subsystem_social_auth_github_secret: Annotated[SecretStr, HeldBy(SmarterKubernetesPodKinds.API)] = Field(
        SecretStr(DEFAULT_MISSING_VALUE),
        description="The OAuth2 secret for GitHub social authentication. Masked by pydantic SecretStr.",
        examples=["your-github-oauth2-secret"],
        title="GitHub OAuth2 Secret",
    )
    """
    The OAuth2 secret for GitHub social authentication.

    Masked by pydantic SecretStr.
    This setting provides the OAuth2 client secret used for GitHub social authentication.
    It is required for enabling users to log in using their GitHub accounts.

    :type: SecretStr
    :default: not set, the ``SET-ME-PLEASE`` placeholder
    :raises SmarterConfigurationError: If the value is not a valid OAuth2 client secret
    """

    @before_field_validator("subsystem_social_auth_github_secret")
    def validate_subsystem_social_auth_github_secret(cls, v: Optional[SecretStr]) -> SecretStr:
        """Validates the `social_auth_github_secret` field.

        Args:
            v (Optional[SecretStr]): The GitHub OAuth2 secret value to validate.
        Returns:
            SecretStr: The validated GitHub OAuth2 secret.
        """
        if str(v) in THE_EMPTY_SET and field_default(cls, "subsystem_social_auth_github_secret") is not None:
            return field_default(cls, "subsystem_social_auth_github_secret")

        if not isinstance(v, SecretStr):
            raise SmarterConfigurationError(f"social_auth_github_secret of type {type(v)} is not a SecretStr.")
        return v

    subsystem_social_auth_linkedin_oauth2_key: Annotated[SecretStr, HeldBy(SmarterKubernetesPodKinds.API)] = Field(
        SecretStr(DEFAULT_MISSING_VALUE),
        description="The OAuth2 key for LinkedIn social authentication. Masked by pydantic SecretStr.",
        examples=["your-linkedin-oauth2-key"],
        title="LinkedIn OAuth2 Key",
    )
    """
    .. deprecated:: 0.13.35.

        This setting is deprecated and will be removed in a future release. LinkedIn social authentication is no longer supported or recommended for new deployments.

    The OAuth2 key for LinkedIn social authentication. Masked by pydantic SecretStr.
    This setting provides the OAuth2 client ID used for LinkedIn social authentication.
    It was required for enabling users to log in using their LinkedIn accounts.

    :type: SecretStr
    :default: not set, the ``SET-ME-PLEASE`` placeholder
    :raises SmarterConfigurationError: If the value is not a valid OAuth2 client ID
    """

    @before_field_validator("subsystem_social_auth_linkedin_oauth2_key")
    def validate_subsystem_social_auth_linkedin_oauth2_key(cls, v: Optional[SecretStr]) -> SecretStr:
        """Validates the `social_auth_linkedin_oauth2_key` field.

        Args:
            v (Optional[SecretStr]): The LinkedIn OAuth2 key value to validate.
        Returns:
            SecretStr: The validated LinkedIn OAuth2 key.
        """
        if str(v) in THE_EMPTY_SET and field_default(cls, "subsystem_social_auth_linkedin_oauth2_key") is not None:
            return field_default(cls, "subsystem_social_auth_linkedin_oauth2_key")
        if not isinstance(v, SecretStr):
            raise SmarterConfigurationError(f"social_auth_linkedin_oauth2_key of type {type(v)} is not a SecretStr.")
        return v

    subsystem_social_auth_linkedin_oauth2_secret: Annotated[SecretStr, HeldBy(SmarterKubernetesPodKinds.API)] = Field(
        SecretStr(DEFAULT_MISSING_VALUE),
        description="The OAuth2 secret for LinkedIn social authentication. Masked by pydantic SecretStr.",
        examples=["your-linkedin-oauth2-secret"],
        title="LinkedIn OAuth2 Secret",
    )
    """
    .. deprecated:: 0.13.35.

        This setting is deprecated and will be removed in a future release. LinkedIn social authentication is no longer supported or recommended for new deployments.

    The OAuth2 secret for LinkedIn social authentication. Masked by pydantic SecretStr.
    This setting provides the OAuth2 client secret used for LinkedIn social authentication.
    It was required for enabling users to log in using their LinkedIn accounts.

    :type: SecretStr
    :default: not set, the ``SET-ME-PLEASE`` placeholder
    :raises SmarterConfigurationError: If the value is not a valid OAuth2 client secret
    """

    @before_field_validator("subsystem_social_auth_linkedin_oauth2_secret")
    def validate_subsystem_social_auth_linkedin_oauth2_secret(cls, v: Optional[SecretStr]) -> SecretStr:
        """Validates the `social_auth_linkedin_oauth2_secret` field.

        Args:
            v (Optional[SecretStr]): The LinkedIn OAuth2 secret value to validate.

        Returns:
            SecretStr: The validated LinkedIn OAuth2 secret.
        """
        if str(v) in THE_EMPTY_SET and field_default(cls, "subsystem_social_auth_linkedin_oauth2_secret") is not None:
            return field_default(cls, "subsystem_social_auth_linkedin_oauth2_secret")
        if not isinstance(v, SecretStr):
            raise SmarterConfigurationError(f"social_auth_linkedin_oauth2_secret of type {type(v)} is not a SecretStr.")
        return v

    subsystem_slack_bot_token: Annotated[
        Optional[SecretStr],
        HeldBy(
            *SmarterPodCapabilities.job_logs,
            *SmarterPodCapabilities.slack_activity,
            *SmarterPodCapabilities.slack_actions,
        ),
    ] = Field(
        None,
        description=(
            "A Slack app's bot token, xoxb-..., which the platform posts its Kubernetes jobs' logs to Slack with, "
            "and reads the dashboard's Latest Runtime Activity with. Masked by pydantic SecretStr."
        ),
        examples=["xoxb-xxxxxxxxxxxx-xxxxxxxxxxxx-xxxxxxxxxxxxxxxxxxxxxxxx"],
        title="Slack Bot Token",
    )
    """
    A Slack app's bot token, ``xoxb-...``, for the platform's Slack service.

    The Helm chart's init Job and nightly database backup post their outcome, and their log, to a
    Slack channel with it, when the chart's ``databaseInit.notifySlackChannel`` or
    ``databaseScheduledBackup.notifySlackChannel`` names one. The bot needs the scopes
    ``chat:write`` and ``files:write``, and must be a member of the channel. The optional Slack
    bot, the Helm chart's ``slack-bot`` subchart, reads the same token from a Secret of its own,
    ``<appName>-env-slack-bot``, which holds only its two tokens.

    The worker posts the messages that an LLMClient's LLM writes to one of :attr:`subsystem_slack_action_channels`
    with it, which needs only ``chat:write``.

    The worker reads the newest messages of :attr:`subsystem_slack_activity_channel` with it too,
    for the dashboard's Latest Runtime Activity widget, which needs the scopes ``channels:history`` and
    ``channels:read`` as well. The app never holds it: it reads the messages that the worker cached.

    The token is sent only to ``slack.com``. See
    :py:class:`smarter.apps.core.infrastructure.services.slack.SlackWebApiService`.

    :type: Optional[SecretStr]
    :default: None if it is not set.
    :raises SmarterConfigurationError: If the value is not a SecretStr.
    """

    @before_field_validator("subsystem_slack_bot_token")
    def validate_subsystem_slack_bot_token(cls, v: Optional[SecretStr]) -> Optional[SecretStr]:
        """Validates the `slack_bot_token` field.

        Args:
            v (Optional[SecretStr]): The Slack bot token to validate.
        Returns:
            Optional[SecretStr]: The validated Slack bot token, or None if it is missing or a placeholder.
        """
        if v in THE_EMPTY_SET:
            v = field_default(cls, "subsystem_slack_bot_token")
        if is_missing_value(v):
            return None

        if not isinstance(v, SecretStr):
            raise SmarterConfigurationError(f"slack_bot_token of type {type(v)} is not a SecretStr")
        return v

    subsystem_slack_activity_channel: Optional[str] = Field(
        None,
        description=(
            "The Slack channel, by name, e.g. smarter, or by id, whose newest messages the dashboard's Latest "
            "Activity widget shows. Empty: the widget is hidden."
        ),
        examples=["smarter"],
        title="Slack Activity Channel",
    )
    """
    The Slack channel whose newest messages the dashboard's Latest Runtime Activity widget shows: ``SMARTER_SUBSYSTEM_SLACK_ACTIVITY_CHANNEL``.

    A name, e.g. ``smarter``, with or without its ``#``, or a channel id, e.g. ``C0123456789``. Every
    few minutes, the worker reads the channel's newest messages with :attr:`subsystem_slack_bot_token`,
    and caches them for the dashboard. See :mod:`smarter.apps.backoffice.console.dashboard.community.slack`. The bot must be
    a member of the channel, with the scopes ``channels:history``, and ``channels:read`` to find a
    channel by its name.

    The deploy action sets it to its ``slack-notify-channel``, the channel that the init Job and the
    nightly backup post to.

    :type: Optional[str]
    :default: None if it is not set, and the widget is hidden.
    :raises SmarterConfigurationError: If the value is not a string.
    """

    @before_field_validator("subsystem_slack_activity_channel")
    def validate_subsystem_slack_activity_channel(cls, v: Optional[str]) -> Optional[str]:
        """Validates the `slack_activity_channel` field.

        Args:
            v (Optional[str]): The channel's name or id.
        Returns:
            Optional[str]: The channel's name, without its ``#``, or its id, or None if it is missing or a placeholder.
        """
        if v in THE_EMPTY_SET:
            v = field_default(cls, "subsystem_slack_activity_channel")
        if is_missing_value(v):
            return None
        if not isinstance(v, str):
            raise SmarterConfigurationError(f"slack_activity_channel of type {type(v)} is not a str.")
        channel = v.strip().lstrip("#")
        if not channel:
            return None
        return channel

    subsystem_slack_action_channels: List[str] = Field(
        [],
        description=(
            "The Slack channels, by name, e.g. registrar, that LLMClients may post to with their actions. A manifest "
            "that names another channel is refused. Empty: no LLMClient posts to Slack."
        ),
        examples=[["registrar", "front-desk"]],
        title="Slack Action Channels",
    )
    """
    The Slack channels that an LLMClient's ``spec.config.actions.slack.channel`` may name: ``SMARTER_SUBSYSTEM_SLACK_ACTION_CHANNELS``.

    A comma-separated list of channel names, with or without their ``#``, e.g. ``registrar, front-desk``. The bot
    token is the platform's, so the operator decides here which channels the LLMs of every account may post to: a
    manifest that names another channel is refused when it is applied, and a channel that is later removed from the
    list stops receiving posts. The worker posts with :attr:`subsystem_slack_bot_token`, whose bot must be a member of
    each channel. See :mod:`smarter.apps.backoffice.llmtool.actions`.

    :type: List[str]
    :default: ``[]``, and no LLMClient posts to Slack.
    :raises SmarterConfigurationError: If the value is not a list of strings.
    """

    @before_field_validator("subsystem_slack_action_channels")
    def validate_subsystem_slack_action_channels(cls, v: Optional[List[str]]) -> List[str]:
        """Validates the `slack_action_channels` field.

        Args:
            v (Optional[List[str]]): The channels' names, as a list or a comma-separated string.
        Returns:
            List[str]: The names, without their ``#``, in lower case, as Slack writes them.
        """
        if v in THE_EMPTY_SET:
            return field_default(cls, "subsystem_slack_action_channels")
        v = comma_separated(v)
        if not isinstance(v, list):
            raise SmarterConfigurationError(f"slack_action_channels of type {type(v)} is not a list: {v}")
        channels = []
        for item in v:
            if not isinstance(item, str):
                raise SmarterConfigurationError(f"slack_action_channels has an item of type {type(item)}: {item}")
            channel = item.strip().lstrip("#").lower()
            if channel:
                channels.append(channel)
        return channels

    subsystem_slack_app_token: Annotated[Optional[SecretStr], HeldBy()] = Field(
        None,
        description="The Slack bot's app-level token, xapp-..., for Socket Mode. Only the Slack bot holds it.",
        examples=["xapp-1-xxxxxxxxxxx-xxxxxxxxxxxxx-xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"],
        title="Slack App Token",
    )
    """
    The Slack bot's app-level token, ``xapp-...``, with which it connects to Slack in Socket Mode.

    Set it with ``SMARTER_SUBSYSTEM_SLACK_APP_TOKEN``. Only the optional Slack bot, the Helm chart's
    ``slack-bot`` subchart, uses it, from its own Secret, ``<appName>-env-slack-bot``. No kind of Smarter pod
    holds it (``HeldBy()``): it is a setting so that the credentials map (:mod:`smarter.common.conf.credentials`)
    keeps it out of every pod's environment.

    :type: Optional[SecretStr]
    :default: None if it is not set.
    :raises SmarterConfigurationError: If the value is not a SecretStr.
    """

    @before_field_validator("subsystem_slack_app_token")
    def validate_subsystem_slack_app_token(cls, v: Optional[SecretStr]) -> Optional[SecretStr]:
        """Validates the `slack_app_token` field.

        Args:
            v (Optional[SecretStr]): The Slack app token to validate.
        Returns:
            Optional[SecretStr]: The validated Slack app token, or None if it is missing or a placeholder.
        """
        if v in THE_EMPTY_SET:
            v = field_default(cls, "subsystem_slack_app_token")
        if is_missing_value(v):
            return None
        if not isinstance(v, SecretStr):
            raise SmarterConfigurationError(f"slack_app_token of type {type(v)} is not a SecretStr")
        return v

    stripe_live_secret_key: Annotated[Optional[SecretStr], HeldBy()] = Field(
        SecretStr(DEFAULT_MISSING_VALUE),
        description="DEPRECATED: The secret key for Stripe live environment.",
        examples=["sk_live_xxxxxxxxxxxxxxxxxxxxxxxx"],
        title="Stripe Live Secret Key",
    )
    """
    .. deprecated:: 0.13.0.

        This setting is deprecated and will be removed in a future release. Please use the new payment processing configuration settings.

    The secret key for Stripe live environment.
    This setting provides the secret key used to authenticate with Stripe's live environment.
    It is used for processing real transactions and payments.

    :type: Optional[str]
    :default: not set, the ``SET-ME-PLEASE`` placeholder
    :raises SmarterConfigurationError: If the value is not a string.
    """

    @before_field_validator("stripe_live_secret_key")
    def validate_stripe_live_secret_key(cls, v: Optional[SecretStr]) -> SecretStr:
        """Validates the `stripe_live_secret_key` field.

        Args:
            v (Optional[SecretStr]): The Stripe live secret key to validate.
        Returns:
            SecretStr: The validated Stripe live secret key.
        """
        if v is None:
            warnings.warn(
                "The 'stripe_live_secret_key' field is deprecated and will be removed in a future release.",
                DeprecationWarning,
                stacklevel=2,
            )
            return field_default(cls, "stripe_live_secret_key")

        if not isinstance(v, SecretStr):
            raise SmarterConfigurationError(f"stripe_live_secret_key of type {type(v)} is not a SecretStr.")
        return v

    stripe_test_secret_key: Annotated[Optional[SecretStr], HeldBy()] = Field(
        SecretStr(DEFAULT_MISSING_VALUE),
        description="DEPRECATED: The secret key for Stripe test environment.",
        examples=["sk_test_xxxxxxxxxxxxxxxxxxxxxxxx"],
        title="Stripe Test Secret Key",
    )
    """
    .. deprecated:: 0.13.0.

        This setting is deprecated and will be removed in a future release. Please use the new payment processing configuration settings.

    The secret key for Stripe test environment.
    This setting provides the secret key used to authenticate with Stripe's test environment.
    It is used for processing test transactions and payments.

    :type: Optional[str]
    :default: not set, the ``SET-ME-PLEASE`` placeholder
    :raises SmarterConfigurationError: If the value is not a string.
    """

    @before_field_validator("stripe_test_secret_key")
    def validate_stripe_test_secret_key(cls, v: Optional[SecretStr]) -> SecretStr:
        """Validates the `stripe_test_secret_key` field.

        Args:
            v (Optional[SecretStr]): The Stripe test secret key to validate.
        Returns:
            SecretStr: The validated Stripe test secret key.
        """
        if v is None:
            warnings.warn(
                "The 'stripe_test_secret_key' field is deprecated and will be removed in a future release.",
                DeprecationWarning,
                stacklevel=2,
            )
            return field_default(cls, "stripe_test_secret_key")

        if not isinstance(v, SecretStr):
            raise SmarterConfigurationError(f"stripe_test_secret_key of type {type(v)} is not a SecretStr.")
        return v


__all__ = ["IntegrationSettings"]
