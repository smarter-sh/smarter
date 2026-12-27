# pylint: disable=no-member,no-self-argument,unused-argument,R0801
"""
Configure the external services that the platform connects to.

Each service is optional. If its credentials aren't set, the feature that depends on it is unavailable, and the rest of
the platform is unaffected:

- **Google and GitHub**, ``subsystem_social_auth_*``: Users sign in with an existing account instead of a password.
- **GitHub**, ``github_token``: SkillPlugins load skills from repositories, and staff submit bug reports.
- **Slack**, ``subsystem_slack_*``: LLMClients post messages, Kubernetes jobs report their results, and the dashboard
  shows the latest activity.
- **Account Manager**, ``account_manager_api_key``: A multitenant platform verifies the subscriptions of its users.

The keys of LLM providers, such as OpenAI, are in :mod:`smarter.common.conf.settings.llm`. The settings here belong to
the platform. A credential of an account, e.g. for its own database, is a Secret resource instead.

All credentials have the type :class:`pydantic.SecretStr`, whose value isn't visible in the log. ``HeldBy`` states which
kinds of pod need a credential, and the others don't receive it. See :mod:`smarter.common.conf.credentials`.
"""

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
    """
    Declare the credentials and options of the external services that the platform connects to.

    :class:`~smarter.common.conf.settings.Settings` inherits this class, so all fields are available from
    ``smarter_settings``. An optional credential that isn't set is None:

    .. code-block:: python

        from smarter.common.conf import smarter_settings

        token = smarter_settings.github_token
        if token is not None:
            headers["Authorization"] = f"Bearer {token.get_secret_value()}"

    The social login credentials, which have the default ``SET-ME-PLEASE``, are the exception. Use
    :func:`~smarter.common.conf.env.is_missing_value` to determine whether one is set.
    """

    account_manager_api_key: Annotated[Optional[SecretStr], HeldBy(SmarterKubernetesPodKinds.API)] = Field(
        None,
        description="The platform's key for Account Manager's subscription status api, which multitenant authentication sends as 'Authorization: Platform <key>'. Masked by pydantic SecretStr.",
        examples=["the key that Account Manager's create_platform_api_key command printed"],
        title="Account Manager API Key",
    )
    """
    The api key with which the platform authenticates itself to Account Manager.

    Account Manager is a separate application that manages the subscriptions of a multitenant platform. When a user
    signs in, the platform requests the status of the user's subscription from it, and sends this key in the header
    ``Authorization: Platform <key>``. See :py:mod:`smarter.apps.core.account.auth.multitenant`.

    To create a key, run the management command ``create_platform_api_key`` in Account Manager. Account Manager accepts
    requests without a key unless its Waffle switch ``require_platform_key`` is on. A platform that isn't multitenant
    doesn't need this setting.

    Environment variable: ``SMARTER_ACCOUNT_MANAGER_API_KEY``

    :type: Optional[SecretStr]
    :default: None
    :raises SmarterConfigurationError: If the value is not a SecretStr.
    """

    @before_field_validator("account_manager_api_key")
    def validate_account_manager_api_key(cls, v: Optional[SecretStr]) -> Optional[SecretStr]:
        """
        Convert an empty value or a placeholder of :attr:`account_manager_api_key` to None.

        :param v: The value.
        :returns: The key, or None.
        :raises SmarterConfigurationError: If the value is not a SecretStr.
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
    The GitHub access token of the platform, which it sends only to ``api.github.com``.

    It has two purposes:

    - **SkillPlugins.** The platform lists the files of a skill in a GitHub repository with the git trees api. GitHub
      limits unauthenticated requests to 60 per hour per IP address. Any token raises the limit, and needs no scope. See
      :py:func:`smarter.apps.backoffice.llmtool.plugin.skill.sources.github.list_github_skill_files`.
    - **Bug reports.** The tool ``create_bug_report`` of the MCPServer, which only staff can call, creates an issue in a
      repository of The Smarter Project. It requires a classic personal access token, ``ghp_...``, with the scope
      ``public_repo``, whose owner is the author of the issue. See
      :py:func:`smarter.apps.backoffice.mcpserver.services.github.bug_reports.create_bug_report`.

    It is unrelated to signing in with GitHub, which uses :attr:`subsystem_social_auth_github_key`.

    Environment variable: ``GITHUB_TOKEN``, without the prefix ``SMARTER_``

    :type: Optional[SecretStr]
    :default: None
    :raises SmarterConfigurationError: If the value is not a SecretStr.
    """

    @before_field_validator("github_token")
    def validate_github_token(cls, v: Optional[SecretStr]) -> Optional[SecretStr]:
        """
        Convert an empty value or a placeholder of :attr:`github_token` to None.

        :param v: The value.
        :returns: The token, or None.
        :raises SmarterConfigurationError: If the value is not a SecretStr.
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
    The client id of the platform's OAuth application at Google, with which users sign in with their Google account.

    Create an OAuth client of the type "Web application" in the `Google Cloud console
    <https://console.cloud.google.com/auth/clients>`__. It provides this id and the secret,
    :attr:`subsystem_social_auth_google_oauth2_secret`. Both must be set.

    Environment variable: ``SMARTER_SUBSYSTEM_SOCIAL_AUTH_GOOGLE_OAUTH2_KEY``

    :type: SecretStr
    :default: The placeholder ``SET-ME-PLEASE``
    :raises SmarterConfigurationError: If the value is not a SecretStr.
    """

    @before_field_validator("subsystem_social_auth_google_oauth2_key")
    def validate_subsystem_social_auth_google_oauth2_key(cls, v: Optional[SecretStr]) -> SecretStr:
        """
        Verify the type of :attr:`subsystem_social_auth_google_oauth2_key`.

        :param v: The value.
        :returns: The client id, or the placeholder if there is no value.
        :raises SmarterConfigurationError: If the value is not a SecretStr.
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
    The client secret of the platform's OAuth application at Google.

    It proves to Google that a sign-in request comes from the platform. It belongs to the client id in
    :attr:`subsystem_social_auth_google_oauth2_key`.

    Environment variable: ``SMARTER_SUBSYSTEM_SOCIAL_AUTH_GOOGLE_OAUTH2_SECRET``

    :type: SecretStr
    :default: The placeholder ``SET-ME-PLEASE``
    :raises SmarterConfigurationError: If the value is not a SecretStr.
    """

    @before_field_validator("subsystem_social_auth_google_oauth2_secret")
    def validate_subsystem_social_auth_google_oauth2_secret(cls, v: Optional[SecretStr]) -> SecretStr:
        """
        Verify the type of :attr:`subsystem_social_auth_google_oauth2_secret`.

        :param v: The value.
        :returns: The client secret, or the placeholder if there is no value.
        :raises SmarterConfigurationError: If the value is not a SecretStr.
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
    The client id of the platform's OAuth application at GitHub, with which users sign in with their GitHub account.

    Create an OAuth app in the `developer settings <https://github.com/settings/developers>`__ of GitHub. It provides
    this id and the secret, :attr:`subsystem_social_auth_github_secret`. Both must be set.

    Environment variable: ``SMARTER_SUBSYSTEM_SOCIAL_AUTH_GITHUB_KEY``

    :type: SecretStr
    :default: The placeholder ``SET-ME-PLEASE``
    :raises SmarterConfigurationError: If the value is not a SecretStr.
    """

    @before_field_validator("subsystem_social_auth_github_key")
    def validate_subsystem_social_auth_github_key(cls, v: Optional[SecretStr]) -> SecretStr:
        """
        Verify the type of :attr:`subsystem_social_auth_github_key`.

        :param v: The value.
        :returns: The client id, or the placeholder if there is no value.
        :raises SmarterConfigurationError: If the value is not a SecretStr.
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
    The client secret of the platform's OAuth application at GitHub.

    It proves to GitHub that a sign-in request comes from the platform. It belongs to the client id in
    :attr:`subsystem_social_auth_github_key`.

    Environment variable: ``SMARTER_SUBSYSTEM_SOCIAL_AUTH_GITHUB_SECRET``

    :type: SecretStr
    :default: The placeholder ``SET-ME-PLEASE``
    :raises SmarterConfigurationError: If the value is not a SecretStr.
    """

    @before_field_validator("subsystem_social_auth_github_secret")
    def validate_subsystem_social_auth_github_secret(cls, v: Optional[SecretStr]) -> SecretStr:
        """
        Verify the type of :attr:`subsystem_social_auth_github_secret`.

        :param v: The value.
        :returns: The client secret, or the placeholder if there is no value.
        :raises SmarterConfigurationError: If the value is not a SecretStr.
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
    The OAuth client id with which users sign in with LinkedIn.

    .. deprecated:: 0.13.35
        Signing in with LinkedIn is no longer supported.

    Environment variable: ``SMARTER_SUBSYSTEM_SOCIAL_AUTH_LINKEDIN_OAUTH2_KEY``

    :type: SecretStr
    :default: The placeholder ``SET-ME-PLEASE``
    :raises SmarterConfigurationError: If the value is not a SecretStr.
    """

    @before_field_validator("subsystem_social_auth_linkedin_oauth2_key")
    def validate_subsystem_social_auth_linkedin_oauth2_key(cls, v: Optional[SecretStr]) -> SecretStr:
        """
        Verify the type of :attr:`subsystem_social_auth_linkedin_oauth2_key`.

        :param v: The value.
        :returns: The client id, or the placeholder if there is no value.
        :raises SmarterConfigurationError: If the value is not a SecretStr.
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
    The OAuth client secret with which users sign in with LinkedIn.

    .. deprecated:: 0.13.35
        Signing in with LinkedIn is no longer supported.

    Environment variable: ``SMARTER_SUBSYSTEM_SOCIAL_AUTH_LINKEDIN_OAUTH2_SECRET``

    :type: SecretStr
    :default: The placeholder ``SET-ME-PLEASE``
    :raises SmarterConfigurationError: If the value is not a SecretStr.
    """

    @before_field_validator("subsystem_social_auth_linkedin_oauth2_secret")
    def validate_subsystem_social_auth_linkedin_oauth2_secret(cls, v: Optional[SecretStr]) -> SecretStr:
        """
        Verify the type of :attr:`subsystem_social_auth_linkedin_oauth2_secret`.

        :param v: The value.
        :returns: The client secret, or the placeholder if there is no value.
        :raises SmarterConfigurationError: If the value is not a SecretStr.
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
    The bot token of a Slack app, ``xoxb-...``, which the platform sends only to ``slack.com``.

    It has three purposes, and the bot must be a member of each channel:

    - The init Job and the backup Job of the Helm chart post their result and log to the channel in
      ``databaseInit.notifySlackChannel`` or ``databaseScheduledBackup.notifySlackChannel``. This requires the scopes
      ``chat:write`` and ``files:write``.
    - The worker posts the messages of LLMClients to the :attr:`subsystem_slack_action_channels`. This requires the
      scope ``chat:write``.
    - The worker reads the latest messages of the :attr:`subsystem_slack_activity_channel`, and caches them for the
      dashboard. This requires the scopes ``channels:history`` and ``channels:read``.

    The ``slack-bot`` subchart reads the same token from its own Kubernetes Secret, ``<appName>-env-slack-bot``. See
    :py:class:`smarter.apps.core.infrastructure.services.slack.SlackWebApiService`.

    Environment variable: ``SMARTER_SUBSYSTEM_SLACK_BOT_TOKEN``

    :type: Optional[SecretStr]
    :default: None
    :raises SmarterConfigurationError: If the value is not a SecretStr.
    """

    @before_field_validator("subsystem_slack_bot_token")
    def validate_subsystem_slack_bot_token(cls, v: Optional[SecretStr]) -> Optional[SecretStr]:
        """
        Convert an empty value or a placeholder of :attr:`subsystem_slack_bot_token` to None.

        :param v: The value.
        :returns: The token, or None.
        :raises SmarterConfigurationError: If the value is not a SecretStr.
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
    The Slack channel whose latest messages the dashboard's Latest Runtime Activity widget displays.

    The value is the name of a channel, e.g. ``smarter``, or its id, e.g. ``C0123456789``. If it isn't set, the
    dashboard doesn't display the widget. The worker reads the messages every few minutes with
    :attr:`subsystem_slack_bot_token`. The deploy action sets this variable to its ``slack-notify-channel``. See
    :mod:`smarter.apps.backoffice.console.dashboard.community.slack`.

    Environment variable: ``SMARTER_SUBSYSTEM_SLACK_ACTIVITY_CHANNEL``

    :type: Optional[str]
    :default: None
    :raises SmarterConfigurationError: If the value is not a string.
    """

    @before_field_validator("subsystem_slack_activity_channel")
    def validate_subsystem_slack_activity_channel(cls, v: Optional[str]) -> Optional[str]:
        """
        Remove a leading ``#`` from :attr:`subsystem_slack_activity_channel`.

        Slack's api expects the name without it.

        :param v: The value.
        :returns: The name or id of the channel, or None if the value is empty or a placeholder.
        :raises SmarterConfigurationError: If the value is not a string.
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
    The Slack channels to which LLMClients can post, separated by commas, e.g. ``registrar, front-desk``.

    The channel in ``spec.config.actions.slack.channel`` of an LLMClient's manifest must be one of these, or the
    manifest is rejected. An LLMClient can no longer post to a channel that is removed from the list. The bot of
    :attr:`subsystem_slack_bot_token` belongs to the platform, so the operator determines the channels that are
    available to the accounts. See :mod:`smarter.apps.backoffice.llmtool.actions`.

    Environment variable: ``SMARTER_SUBSYSTEM_SLACK_ACTION_CHANNELS``

    :type: List[str]
    :default: An empty list, which prevents all LLMClients from posting to Slack
    :raises SmarterConfigurationError: If the value isn't a list of strings.
    """

    @before_field_validator("subsystem_slack_action_channels")
    def validate_subsystem_slack_action_channels(cls, v: Optional[List[str]]) -> List[str]:
        """
        Split :attr:`subsystem_slack_action_channels` into a list, and normalize the names.

        A leading ``#`` is removed, and the names are converted to lower case, so that ``#Registrar`` in the
        configuration permits ``registrar`` in a manifest.

        :param v: A list, or a comma-separated string.
        :returns: The names of the channels.
        :raises SmarterConfigurationError: If the value isn't a list of strings.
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
    The app-level token of the Slack bot, ``xapp-...``, for Slack's Socket Mode.

    Only the ``slack-bot`` subchart of the Helm chart uses it, from its own Kubernetes Secret,
    ``<appName>-env-slack-bot``. The setting exists so that :mod:`smarter.common.conf.credentials` excludes the token
    from the environment of every Smarter pod.

    Environment variable: ``SMARTER_SUBSYSTEM_SLACK_APP_TOKEN``

    :type: Optional[SecretStr]
    :default: None
    :raises SmarterConfigurationError: If the value is not a SecretStr.
    """

    @before_field_validator("subsystem_slack_app_token")
    def validate_subsystem_slack_app_token(cls, v: Optional[SecretStr]) -> Optional[SecretStr]:
        """
        Convert an empty value or a placeholder of :attr:`subsystem_slack_app_token` to None.

        :param v: The value.
        :returns: The token, or None.
        :raises SmarterConfigurationError: If the value is not a SecretStr.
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
    The secret key of Stripe's live mode.

    .. deprecated:: 0.13.0
        The platform doesn't use this setting.

    Environment variable: ``SMARTER_STRIPE_LIVE_SECRET_KEY``

    :type: Optional[SecretStr]
    :default: The placeholder ``SET-ME-PLEASE``
    :raises SmarterConfigurationError: If the value is not a SecretStr.
    """

    @before_field_validator("stripe_live_secret_key")
    def validate_stripe_live_secret_key(cls, v: Optional[SecretStr]) -> SecretStr:
        """
        Verify the type of :attr:`stripe_live_secret_key`.

        :param v: The value.
        :returns: The value. If it is None, a deprecation warning is issued, and the placeholder is returned.
        :raises SmarterConfigurationError: If the value is not a SecretStr.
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
    The secret key of Stripe's test mode.

    .. deprecated:: 0.13.0
        The platform doesn't use this setting.

    Environment variable: ``SMARTER_STRIPE_TEST_SECRET_KEY``

    :type: Optional[SecretStr]
    :default: The placeholder ``SET-ME-PLEASE``
    :raises SmarterConfigurationError: If the value is not a SecretStr.
    """

    @before_field_validator("stripe_test_secret_key")
    def validate_stripe_test_secret_key(cls, v: Optional[SecretStr]) -> SecretStr:
        """
        Verify the type of :attr:`stripe_test_secret_key`.

        :param v: The value.
        :returns: The value. If it is None, a deprecation warning is issued, and the placeholder is returned.
        :raises SmarterConfigurationError: If the value is not a SecretStr.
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
