# pylint: disable=W0718
"""The LLMClient broker's conversion between an LLMClient manifest and the Django ORM, and the manifest itself."""

from typing import Optional

from django.forms.models import model_to_dict

from smarter.apps.backoffice.llmtool.signals import broker_ready
from smarter.apps.core.account.hierarchy.sharing import resolve_by_name_or_none
from smarter.apps.core.account.models import UserProfile
from smarter.apps.core.journal.enum import SmarterJournalCliCommands
from smarter.apps.core.manifest.models import client_manifest_validation
from smarter.apps.core.secret.models import Secret
from smarter.apps.core.secret.utils import resolve_secret
from smarter.apps.frontoffice.interview.models import Interview
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.metadata import (
    SAMLLMClientMetadata,
)
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.model import (
    SAMLLMClient,
)
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec import (
    SAMLLMClientSpec,
)
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config import (
    SAMLLMClientSpecConfig,
)
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.actions import (
    SAMLLMClientSpecConfigActions,
)
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.agents import (
    SAMLLMClientSpecConfigAgents,
    SAMLLMClientSpecConfigAgentsLLMClient,
)
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.approval import (
    SAMLLMClientSpecConfigApproval,
)
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.authentication import (
    SAMLLMClientSpecConfigAuthentication,
)
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.compaction import (
    SAMLLMClientSpecConfigCompaction,
)
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.feedback import (
    SAMLLMClientSpecConfigFeedback,
)
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.media import (
    SAMLLMClientSpecConfigMedia,
)
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.memory import (
    SAMLLMClientSpecConfigMemory,
)
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.profile import (
    SAMLLMClientSpecConfigProfile,
)
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.prompt import (
    SAMLLMClientSpecConfigPrompt,
)
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.styles import (
    SAMLLMClientSpecConfigStyles,
)
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.status import (
    SAMLLMClientStatus,
)
from smarter.apps.frontoffice.llmclient.models import (
    LLMClient,
    LLMClientAgent,
    LLMClientExtensions,
    LLMClientGuardrails,
    LLMClientMCPClients,
    LLMClientPlugin,
    LLMClientVectorsearches,
)
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.manifest.broker import (
    SAMBrokerNotFoundError,
    SAMBrokerNotReadyError,
)
from smarter.lib.manifest.enum import (
    SAMMetadataKeys,
)
from smarter.lib.typing import SmarterDictType, required

from .common import (
    SAMLLMClientBrokerError,
)
from .identity import (
    LLMClientBrokerIdentity,
)

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.LLM_CLIENT_LOGGING, SmarterWaffleSwitches.MANIFEST_LOGGING]
)


class LLMClientBrokerConversion(LLMClientBrokerIdentity):
    """
    The second part of :class:`SAMLLMClientBroker`: converting between an LLMClient manifest and its Django rows.

    :meth:`manifest_to_django_orm` turns the manifest's ``spec.config`` into the LLMClient's fields, which
    :meth:`~LLMClientBrokerCommands.apply` writes. Each optional section of the config has its own pair of
    converters, one in each direction: ``authentication`` (with the Secret that it names), ``feedback``,
    ``experiment``, ``profile``, ``memory``, ``approval``, ``actions``, ``media``, and the ``interview`` that the LLMClient starts each chat
    with.

    :meth:`django_orm_to_manifest_dict` goes the other way: it builds the manifest from the LLMClient's row and
    the rows of what it uses, as ``describe`` prints it. :attr:`manifest` is that manifest, or the one that the
    broker was given, as a Pydantic model, and :attr:`ready` says whether the broker has one to work with.

    It extends :class:`LLMClientBrokerIdentity`, and :class:`LLMClientBrokerRelations` extends it.
    """

    def manifest_to_django_orm(self) -> SmarterDictType:
        """
        Convert the Smarter API LLMClient manifest into a dictionary suitable for creating or updating a Django ORM LLMClient model.

        This method extracts all relevant configuration, metadata, and versioning information from the loaded manifest
        and transforms it into a dictionary format compatible with Django ORM operations. The manifest's
        ``spec.config.prompt`` is first dumped and converted from camelCase to snake_case to match Django's field
        naming conventions. Its ``spec.config.styles`` is stored as is, with its camelCase keys and without the
        settings that it leaves out, in the ``styles`` field.

        The resulting dictionary includes the account, name, description, and version fields from the manifest metadata,
        as well as all configuration fields from the manifest specification. This dictionary can be used to instantiate
        or update a LLMClient ORM model instance in the database.

        If the manifest is not loaded or is invalid, an exception is raised to indicate that the broker is not ready
        to perform the transformation.

        :returns: A dictionary containing all fields required to create or update a Django ORM LLMClient model.
        :rtype: dict

        :raises SAMBrokerNotReadyError: If the manifest is not loaded or cannot be found.
        :raises SAMLLMClientBrokerError: If the manifest configuration cannot be converted to a dictionary.
        """
        if not self.manifest:
            raise SAMBrokerNotReadyError(
                f"Manifest not loaded for {self.kind} broker. Cannot convert to Django ORM.", thing=self.kind
            )
        metadata = super().manifest_to_django_orm()

        original_config = self.manifest.spec.config.prompt.model_dump()
        config_dump = self.to_snake_case(original_config)
        if not isinstance(config_dump, dict):
            raise SAMLLMClientBrokerError(
                f"Failed to convert {self.kind} {self.manifest.metadata.name} to dict. Got {type(config_dump)}",
                thing=self.kind,
            )
        # to_snake_case() also converts the strings in lists, which are values, e.g. the
        # appExamplePrompts, so lists are restored as is.
        for key, value in original_config.items():
            if isinstance(value, list):
                config_dump[str(self.to_snake_case(key))] = value
        # a manifest without deployed keeps the llmclient's deployed state, so that applying a deployed
        # llmclient's manifest again doesn't undeploy it. A new llmclient is then not deployed.
        if config_dump.get("deployed") is None:
            config_dump.pop("deployed", None)
        styles = self.manifest.spec.config.styles
        config_dump["styles"] = styles.model_dump(mode="json", exclude_none=True) if styles else {}
        retval = {
            **metadata,
            **config_dump,
            **self.authentication_to_django_orm(),
            **self.feedback_to_django_orm(),
            "interview": self.resolve_interview(self.manifest.spec.config.interview),
            "experiment": self.experiment_to_django_orm(),
            "profile": self.profile_to_django_orm(),
            "memory": self.memory_to_django_orm(),
            "approval": self.approval_to_django_orm(),
            "actions": self.actions_to_django_orm(),
            "media": self.media_to_django_orm(),
            "compaction": self.compaction_to_django_orm(),
            "agents_max_per_conversation": self.agents_max_per_conversation(),
        }
        logger.debug(
            "converted manifest to Django ORM dict: %s",
            retval,
        )

        return retval

    def resolve_authentication_secret(self, name: Optional[str]) -> Optional[Secret]:
        """
        Return the Secret that ``spec.config.authentication.secret`` names.

        It must be the user's own, or one of their account's that they may use: see
        :func:`smarter.apps.core.secret.utils.resolve_secret`.

        :param name: The Secret's name, or None.
        :returns: The Secret, or None without a name.
        :raises SAMBrokerNotFoundError: If there is no such Secret.
        :raises SAMLLMClientBrokerError: If its value is too short to sign tokens with.
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.frontoffice.llmclient.end_users import MINIMUM_SECRET_LENGTH

        if not name:
            return None
        if not self.user_profile:
            raise SAMBrokerNotReadyError("user_profile is not set.", thing=self.kind)
        command = SmarterJournalCliCommands.APPLY
        secret = resolve_secret(name, self.user_profile)
        if secret is None:
            raise SAMBrokerNotFoundError(
                f"spec.config.authentication.secret: Secret {name} not found in the account of {self.user_profile}, "
                "or not yours to use.",
                thing=self.kind,
                command=command,
            )
        value = secret.get_secret() or ""
        if len(value.encode()) < MINIMUM_SECRET_LENGTH:
            raise SAMLLMClientBrokerError(
                f"spec.config.authentication.secret: the value of Secret {name} is shorter than "
                f"{MINIMUM_SECRET_LENGTH} characters, so the tokens that it signs could be forged.",
                thing=self.kind,
                command=command,
            )
        return secret

    def resolve_interview(self, name: Optional[str]) -> Optional[Interview]:
        """
        Return the Interview that ``spec.config.interview`` names, the nearest that this broker's user may use.

        See :meth:`resolve_guardrail`.

        :param name: The Interview's name, or None.
        :returns: The Interview, or None without a name.
        :raises SAMBrokerNotFoundError: If the user may use no Interview by that name.
        """
        if not name:
            return None
        if not self.user_profile:
            raise SAMBrokerNotReadyError("user_profile is not set.", thing=self.kind)
        interview: Optional[Interview] = resolve_by_name_or_none(
            Interview.objects, name, self.user_profile  # type: ignore[arg-type]
        )
        if interview is None:
            raise SAMBrokerNotFoundError(
                f"spec.config.interview: Interview {name} not found in the account of {self.user_profile}, "
                "or not yours to use.",
                thing=self.kind,
                command=SmarterJournalCliCommands.APPLY,
            )
        return interview

    def authentication_to_django_orm(self) -> SmarterDictType:
        """
        Return the LLMClient's fields for the manifest's ``spec.config.authentication``.

        A manifest without it makes every chat session anonymous.

        :returns: The fields, by name.
        """
        authentication = self.manifest.spec.config.authentication if self.manifest else None
        if authentication is None:
            authentication = SAMLLMClientSpecConfigAuthentication()
        return {
            "authentication_mode": authentication.mode,
            "authentication_secret": self.resolve_authentication_secret(authentication.secret),
            "authentication_issuer": authentication.issuer or "",
            "authentication_audience": authentication.audience or "",
        }

    @staticmethod
    def authentication_to_manifest(llmclient: LLMClient) -> Optional[SAMLLMClientSpecConfigAuthentication]:
        """
        Return the manifest's ``spec.config.authentication`` for an LLMClient.

        It isn't validated: an LLMClient whose Secret was deleted can still be described, and fixed.

        :param llmclient: The LLMClient.
        :returns: The settings, or None if every chat session is anonymous.
        """
        if llmclient.authentication_mode == LLMClient.AuthenticationModes.ANONYMOUS:
            return None
        secret = llmclient.authentication_secret
        return SAMLLMClientSpecConfigAuthentication.model_construct(
            mode=llmclient.authentication_mode,  # type: ignore[arg-type]
            secret=secret.name if secret else None,
            issuer=llmclient.authentication_issuer or None,
            audience=llmclient.authentication_audience or None,
        )

    def feedback_to_django_orm(self) -> SmarterDictType:
        """
        Return the LLMClient's fields for the manifest's ``spec.config.feedback``.

        A manifest without it turns feedback off.

        :returns: The fields, by name.
        """
        feedback = self.manifest.spec.config.feedback if self.manifest else None
        if feedback is None:
            feedback = SAMLLMClientSpecConfigFeedback()
        return {
            "feedback_buttons": feedback.buttons,
            "feedback_swipe": feedback.swipe,
        }

    @staticmethod
    def feedback_to_manifest(llmclient: LLMClient) -> Optional[SAMLLMClientSpecConfigFeedback]:
        """
        Return the manifest's ``spec.config.feedback`` for an LLMClient.

        :param llmclient: The LLMClient.
        :returns: The settings, or None if the chat doesn't ask for feedback.
        """
        if not llmclient.feedback_buttons and not llmclient.feedback_swipe:
            return None
        return SAMLLMClientSpecConfigFeedback(buttons=llmclient.feedback_buttons, swipe=llmclient.feedback_swipe)

    def experiment_to_django_orm(self) -> Optional[SmarterDictType]:
        """
        Return the LLMClient's ``experiment`` field for the manifest's ``spec.config.experiment``.

        A manifest without it ends the LLMClient's experiment. The results of past experiments stay in the chat
        sessions' assignments and choices, which name the experiment.

        :returns: The experiment as JSON, without the settings that it leaves out, or None.
        """
        experiment = self.manifest.spec.config.experiment if self.manifest else None
        if experiment is None:
            return None
        experiment_json = experiment.model_dump(mode="json", exclude_none=True)
        return experiment_json

    def profile_to_django_orm(self) -> Optional[SmarterDictType]:
        """
        Return the LLMClient's ``profile`` field for the manifest's ``spec.config.profile``.

        A manifest without it stops profiling. The profiles that the LLMClient has kept stay until their retention
        period ends, or their visitors ask to be forgotten.

        :returns: The settings as JSON, or None.
        """
        profile: Optional[SAMLLMClientSpecConfigProfile] = self.manifest.spec.config.profile if self.manifest else None
        if profile is None:
            return None
        profile_json = profile.model_dump(mode="json")
        return profile_json

    def memory_to_django_orm(self) -> Optional[SmarterDictType]:
        """
        Return the LLMClient's ``memory`` field for the manifest's ``spec.config.memory``.

        A manifest without it stops remembering. The facts that the LLMClient has kept stay until their visitors'
        retention period ends, or the visitors ask to be forgotten.

        :returns: The settings as JSON, or None.
        """
        memory: Optional[SAMLLMClientSpecConfigMemory] = self.manifest.spec.config.memory if self.manifest else None
        if memory is None:
            return None
        memory_json = memory.model_dump(mode="json")
        return memory_json

    def approval_to_django_orm(self) -> Optional[SmarterDictType]:
        """
        Return the LLMClient's ``approval`` field for the manifest's ``spec.config.approval``.

        Each approver must be a user of the LLMClient's account: a name that matches nobody would leave a request
        that nobody can decide.

        :returns: The settings as JSON, or None for the defaults.
        :raises SAMLLMClientBrokerError: If an approver is not a user of the account.
        """
        approval: Optional[SAMLLMClientSpecConfigApproval] = (
            self.manifest.spec.config.approval if self.manifest else None
        )
        if approval is None:
            return None
        unknown = self.unknown_approvers(approval.approvers)
        if unknown:
            names = ", ".join(unknown)
            raise SAMLLMClientBrokerError(
                f"spec.config.approval.approvers must be users of the LLMClient's account. These are not: {names}",
                thing=self.kind,
            )
        approval_json = approval.model_dump(mode="json")
        return approval_json

    def actions_to_django_orm(self) -> Optional[SmarterDictType]:
        """
        Return the LLMClient's ``actions`` field for the manifest's ``spec.config.actions``.

        A Slack channel must be one of the platform's ``SMARTER_SUBSYSTEM_SLACK_ACTION_CHANNELS``: the bot token is
        the platform's, so its operator decides where LLMs may post.

        :returns: The settings as JSON, or None when the LLM takes no actions.
        :raises SAMLLMClientBrokerError: If the Slack channel is not one that the platform allows.
        """
        actions: Optional[SAMLLMClientSpecConfigActions] = self.manifest.spec.config.actions if self.manifest else None
        if actions is None:
            return None
        if actions.slack is not None and actions.slack.channel not in smarter_settings.subsystem_slack_action_channels:
            raise SAMLLMClientBrokerError(
                f"spec.config.actions.slack.channel {actions.slack.channel} is not one of the Slack channels that this "
                "platform allows. Its operator lists them in SMARTER_SUBSYSTEM_SLACK_ACTION_CHANNELS.",
                thing=self.kind,
            )
        actions_json = actions.model_dump(mode="json", exclude_none=True)
        return actions_json

    def media_to_django_orm(self) -> Optional[SmarterDictType]:
        """
        Return the LLMClient's ``media`` field for the manifest's ``spec.config.media``.

        Each of ``images``, ``speech`` and ``transcription`` names a provider, the LLMClient's own by default, which the
        owner must be able to read, which must speak OpenAI's api, the one whose media endpoints Smarter calls, and
        which must list the model. ``attachments`` needs no provider of its own.

        :returns: The settings as JSON, or None when the LLMClient makes no media.
        :raises SAMLLMClientBrokerError: If a provider can't be used, or doesn't list the model.
        """
        media: Optional[SAMLLMClientSpecConfigMedia] = self.manifest.spec.config.media if self.manifest else None
        if media is None:
            return None
        default_provider = self.manifest.spec.config.prompt.provider if self.manifest else None
        for kind, settings in (
            ("images", media.images),
            ("speech", media.speech),
            ("transcription", media.transcription),
        ):
            if settings is None:
                continue
            provider_name = settings.provider or default_provider
            self.verify_media_model(kind, provider_name, settings.model)
        media_json = media.model_dump(mode="json", exclude_none=True)
        return media_json

    def verify_media_model(self, kind: str, provider_name: Optional[str], model: str) -> None:
        """
        Check that one kind of media can be made with a provider and a model.

        :param kind: ``images``, ``speech`` or ``transcription``, for the error message.
        :param provider_name: The provider's name.
        :param model: The model's name.
        :raises SAMLLMClientBrokerError: If the owner can't read an active provider of that name, it doesn't speak
            OpenAI's api, or it doesn't list the model.
        """
        # imported here, because the provider app's models import the llmclient app's.
        # pylint: disable=import-outside-toplevel
        from smarter.apps.backoffice.llmtool.media.providers import (
            media_provider,
            speaks_openai,
        )
        from smarter.apps.backoffice.provider.models import ProviderModel

        user = self.user_profile.user if self.user_profile else None
        provider = media_provider(provider_name, user)
        if provider is None:
            raise SAMLLMClientBrokerError(
                f"spec.config.media.{kind}: there is no active Provider {provider_name} that the owner may use.",
                thing=self.kind,
            )
        if not speaks_openai(provider):
            raise SAMLLMClientBrokerError(
                f"spec.config.media.{kind}: Provider {provider_name} speaks {provider.api}. Media need a provider "
                "that speaks OpenAI's api: name one in its provider field.",
                thing=self.kind,
            )
        if not ProviderModel.objects.filter(provider=provider, name=model).exists():
            raise SAMLLMClientBrokerError(
                f"spec.config.media.{kind}.model: Provider {provider_name} doesn't list the model {model}.",
                thing=self.kind,
            )

    def compaction_to_django_orm(self) -> Optional[SmarterDictType]:
        """
        Return the LLMClient's ``compaction`` field for the manifest's ``spec.config.compaction``.

        A ``model`` that writes the summaries must be one that the LLMClient's own Provider lists, since the
        summaries are sent through it.

        :returns: The settings as JSON, or None when the manifest has no block, and the defaults apply.
        :raises SAMLLMClientBrokerError: If the LLMClient's Provider doesn't list the model.
        """
        compaction: Optional[SAMLLMClientSpecConfigCompaction] = (
            self.manifest.spec.config.compaction if self.manifest else None
        )
        if compaction is None:
            return None
        if compaction.model is not None:
            provider_name = self.manifest.spec.config.prompt.provider if self.manifest else None
            self.verify_compaction_model(provider_name, compaction.model)
        compaction_json = compaction.model_dump(mode="json", exclude_none=True)
        return compaction_json

    def verify_compaction_model(self, provider_name: Optional[str], model: str) -> None:
        """
        Check that the LLMClient's Provider lists the model that writes its summaries.

        :param provider_name: The name of the LLMClient's Provider, or None for the platform's default.
        :param model: The model's name.
        :raises SAMLLMClientBrokerError: If no active Provider of that name lists the model.
        """
        # imported here, because the provider app's models import the llmclient app's.
        # pylint: disable=import-outside-toplevel
        from smarter.apps.backoffice.provider.models import ProviderModel

        if provider_name is None:
            provider_name = smarter_settings.llm_default_provider
        models = ProviderModel.objects.filter(provider__name=provider_name, provider__is_active=True, name=model)
        if not models.exists():
            raise SAMLLMClientBrokerError(
                f"spec.config.compaction.model: Provider {provider_name} doesn't list the model {model}. The "
                "summaries are written through the LLMClient's own Provider: name one of its models.",
                thing=self.kind,
            )

    def agents_max_per_conversation(self) -> Optional[int]:
        """
        Return the LLMClient's ``agents_max_per_conversation`` field for the manifest's ``spec.config.agents``.

        The LLMClients that the manifest lists are linked by :meth:`LLMClientBrokerRelations._apply_agents`.

        :returns: The manifest's ``maxPerConversation``, or None when it lists no agents.
        """
        agents = self.manifest.spec.config.agents if self.manifest else None
        if agents is None:
            return None
        return agents.maxPerConversation

    @staticmethod
    def agents_to_manifest(llmclient: LLMClient) -> Optional[SAMLLMClientSpecConfigAgents]:
        """
        Return the manifest's ``spec.config.agents``, from the LLMClient's links to the LLMClients that it may ask.

        An agent of another account than the LLMClient's is named with its ``accountNumber``, as the manifest that
        linked it had to.

        :param llmclient: The LLMClient.
        :returns: The settings, or None when it may ask no other LLMClient.
        """
        if llmclient.agents_max_per_conversation is None:
            return None
        links = LLMClientAgent.links_of(llmclient)
        if not links:
            return None
        own_account_id = llmclient.user_profile.account_id  # type: ignore[union-attr]
        agents = []
        for link in links:
            agent_account = link.agent.user_profile.account  # type: ignore[union-attr]
            account_number = None
            if agent_account.pk != own_account_id:
                account_number = agent_account.account_number
            entry = SAMLLMClientSpecConfigAgentsLLMClient(
                name=link.agent.name,
                accountNumber=account_number,
                description=link.description or None,
            )
            agents.append(entry)
        settings = SAMLLMClientSpecConfigAgents(
            llmClients=agents, maxPerConversation=llmclient.agents_max_per_conversation
        )
        return settings

    def unknown_approvers(self, usernames: list[str]) -> list[str]:
        """
        Return the usernames that are not users of the broker's account.

        :param usernames: The manifest's approvers.
        :returns: The ones that match no user of the account, in the manifest's order.
        """
        if not usernames:
            return []
        account = required(self.account, "account")
        known = set(
            UserProfile.objects.filter(account=account, user__username__in=usernames).values_list(
                "user__username", flat=True
            )
        )
        unknown = []
        for username in usernames:
            if username not in known:
                unknown.append(username)
        return unknown

    # the return value is a Pydantic model_dump(), whose keys are already camelCase. It is
    # not passed through @camel_case(), which would also convert the names in lists, e.g.
    # spec.plugins and spec.mcpClients.
    def django_orm_to_manifest_dict(self) -> Optional[SmarterDictType]:
        """
        Transform the Django ORM LLMClient model instance into a dictionary compatible with the Smarter API LLMClient manifest format.

        This method converts the current LLMClient ORM model and its related resources (plugins, extensions, API key)
        into a dictionary structure that matches the expected schema for a Pydantic manifest. The conversion includes
        renaming fields from snake_case to camelCase, removing internal-only fields, and assembling metadata, spec,
        and status sections as required by the manifest.

        The resulting dictionary contains all configuration, metadata, plugin, function, and status information
        necessary to reconstruct the manifest for the llmclient. This enables seamless round-trip conversion between
        database state and manifest representation.

        If the LLMClient model is not available, the method logs a warning and returns ``None``. If the conversion
        fails, an exception is raised to indicate the error.

        :returns: A dictionary representing the Smarter API LLMClient manifest, or ``None`` if the LLMClient model is not set.
        :rtype: Optional[dict]

        :raises SAMLLMClientBrokerError: If the ORM model cannot be converted to a manifest dictionary.

        See also:

        - :py:meth:`smarter.apps.frontoffice.llmclient.manifest.brokers.llmclient.SAMLLMClientBroker.manifest_to_django_orm`
        - :py:class:`smarter.apps.frontoffice.llmclient.manifest.models.llmclient.SAMLLMClient`
        - :py:class:`smarter.apps.frontoffice.llmclient.manifest.models.llmclient.metadata.SAMLLMClientMetadata`
        - :py:class:`smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.SAMLLMClientSpec`
        - :py:class:`smarter.apps.frontoffice.llmclient.manifest.models.llmclient.status.SAMLLMClientStatus`
        """
        if not self.account:
            raise SAMBrokerNotReadyError(
                f"Account not loaded for {self.kind} broker. Cannot convert Django ORM to manifest dict.",
                thing=self.kind,
            )
        if not self.user_profile:
            raise SAMBrokerNotReadyError(
                f"User profile not loaded for {self.kind} broker. Cannot convert Django ORM to manifest dict.",
                thing=self.kind,
            )
        if not self.llmclient:
            logger.warning(
                "called without a LLMClient. This could affect broker operations.",
            )
            return None
        llmclient_dict = model_to_dict(self.llmclient)
        llmclient_dict = self.to_camel_case(llmclient_dict)
        if not isinstance(llmclient_dict, dict):
            raise SAMLLMClientBrokerError(
                f"Failed to convert {self.kind} {self.llmclient.name} to dict", thing=self.kind
            )
        llmclient_dict.pop("id")
        llmclient_dict.pop("name")
        llmclient_dict.pop("description")
        llmclient_dict.pop("version")
        llmclient_dict.pop("sharing")
        # spec.config.agents, which agents_to_manifest() builds with the LLMClient's links to its agents.
        llmclient_dict.pop("agentsMaxPerConversation", None)

        plugins = LLMClientPlugin.objects.filter(llmclient=self.llmclient)
        plugin_names = [plugin.plugin_meta.name for plugin in plugins]

        extension_slugs = list(
            LLMClientExtensions.objects.filter(llmclient=self.llmclient)
            .order_by("extension__slug")
            .values_list("extension__slug", flat=True)
        )

        mcpclient_names = [
            link.mcpclient.name
            for link in LLMClientMCPClients.objects.filter(llmclient=self.llmclient).select_related("mcpclient")
        ]
        guardrail_names = [
            link.guardrail.name
            for link in LLMClientGuardrails.objects.filter(llmclient=self.llmclient).select_related("guardrail")
        ]
        vectorsearch_names = [
            link.vectorsearch.name
            for link in LLMClientVectorsearches.objects.filter(llmclient=self.llmclient)
            .select_related("vectorsearch")
            .order_by("vectorsearch__name")
        ]

        # spec.apiKey is the SmarterAuthToken's name, which is what apply() looks it up by.
        api_key = self.llmclient_api_key.api_key.name if self.llmclient_api_key else None

        meta = SAMLLMClientMetadata(
            name=self.llmclient.name,
            description=self.llmclient.description,
            version=self.llmclient.version,
            tags=self.llmclient.tags_list,
            annotations=self.llmclient.annotations,
        )
        styles = llmclient_dict.pop("styles", None)
        spec_config = SAMLLMClientSpecConfig(
            prompt=SAMLLMClientSpecConfigPrompt(**llmclient_dict),
            styles=SAMLLMClientSpecConfigStyles(**styles) if styles else None,
            authentication=self.authentication_to_manifest(self.llmclient),
            feedback=self.feedback_to_manifest(self.llmclient),
            interview=self.llmclient.interview.name if self.llmclient.interview else None,
            experiment=self.llmclient.experiment_settings(),
            profile=self.llmclient.profile_settings(),
            memory=self.llmclient.memory_settings(),
            approval=self.llmclient.approval_settings() if self.llmclient.approval else None,
            actions=self.llmclient.actions_settings(),
            media=self.llmclient.media_settings(),
            compaction=self.llmclient.compaction_settings(),
            agents=self.agents_to_manifest(self.llmclient),
        )
        spec = SAMLLMClientSpec(
            sharing=self.llmclient.sharing,  # type: ignore[arg-type]
            config=spec_config,
            plugins=plugin_names,
            extensions=extension_slugs or None,
            guardrails=guardrail_names or None,
            mcpClients=mcpclient_names or None,
            vectorsearches=vectorsearch_names or None,
            apiKey=api_key,
        )
        status = SAMLLMClientStatus(
            accountNumber=required(self.account.account_number, "account.account_number"),
            username=self.user_profile.user.username,
            recordLocator=self.llmclient.record_locator,
            created=required(self.llmclient.created_at, "llmclient.created_at"),
            modified=required(self.llmclient.updated_at, "llmclient.updated_at"),
            deployed=bool(self.llmclient.deployed),
            defaultHost=self.llmclient.default_host,
            sandboxHost=self.llmclient.sandbox_host,
            hostname=self.llmclient.hostname,
            dnsVerificationStatus=required(self.llmclient.dns_verification_status, "llmclient.dns_verification_status"),
            customUrl=self.llmclient.custom_url,
            defaultUrl=self.llmclient.default_url,
            sandboxUrl=self.llmclient.sandbox_url,
            url=self.llmclient.url,
            urlLLMClient=self.llmclient.url_llmclient,
            urlChatConfig=self.llmclient.url_chat_config,
            urlChatapp=self.llmclient.url_chatapp,
        )
        model = SAMLLMClient(
            apiVersion=self.api_version,
            kind=self.kind,
            metadata=meta,
            spec=spec,
            status=status,
        )

        logger.debug(
            "converted LLMClient %s to manifest dict: %s",
            self.llmclient.name,
            model.model_dump(),
        )
        return model.model_dump()

    @property
    def manifest(self) -> Optional[SAMLLMClient]:
        """
        Returns the Smarter API LLMClient manifest as a Pydantic model.

        This method constructs and returns an instance of the ``SAMLLMClient`` Pydantic model,
        which represents the full manifest for a Smarter API LLMClient. The manifest contains
        all configuration, metadata, and specification details required to describe and deploy
        an llmclient within the Smarter platform.

        The manifest is initialized from the client's manifest data, which
        supplies the manifest's API version, kind, metadata, and specification, which are
        passed to the respective fields of the ``SAMLLMClient`` model. The metadata and spec
        fields are themselves Pydantic models (``SAMLLMClientMetadata`` and ``SAMLLMClientSpec``),
        and are recursively initialized with their corresponding data.

        Unlike child models, which are automatically cascade-initialized by Pydantic when
        constructing the parent model, the top-level manifest model must be explicitly
        instantiated in this method. This ensures that all manifest data is validated and
        structured according to the schema defined by the ``SAMLLMClient`` model.

        If the manifest has already been initialized and cached, this method returns the
        cached instance. If there is manifest data, whose kind was checked when it was set,
        a new manifest instance is created and cached before returning.

        :returns: An instance of ``SAMLLMClient`` representing the llmclient manifest, or ``None``
                if the manifest cannot be initialized.
        :rtype: Optional[SAMLLMClient]
        """
        if self._manifest:
            if not isinstance(self._manifest, SAMLLMClient):
                raise SAMLLMClientBrokerError("Cached manifest is not a SAMLLMClient instance", thing=self.kind)
            return self._manifest
        if self.manifest_data is not None:
            logger.debug(
                "initializing %s from manifest data with name %s",
                self.kind,
                (self.manifest_metadata or {}).get(SAMMetadataKeys.NAME.value, "unknown"),
            )
            # validated as a client's manifest, so that, e.g., the styles' image urls are checked to
            # be available. See smarter.apps.core.manifest.models.client_manifest_validation.
            with client_manifest_validation():
                self._manifest = SAMLLMClient.model_validate(self.manifest_sections)
            return self._manifest
        if self._llmclient:
            self._manifest = self.django_orm_to_manifest_dict()  # type: ignore
            if self._manifest:
                logger.debug(
                    "initialized from manifest data for existing LLMClient %s with name %s",
                    self._llmclient,
                    self._llmclient.name,
                )
                return self._manifest
        else:
            logger.debug(
                "could not initialize",
            )
        return self._manifest

    @property
    def ready(self) -> bool:
        """
        Check if the broker is ready for operations.

        This property determines whether the broker has been properly initialized
        and is ready to perform its functions. A broker is considered ready if
        it has a valid manifest loaded, either from raw data, a manifest dict, or
        existing Django ORM models.

        :returns: ``True`` if the broker is ready, ``False`` otherwise.
        :rtype: bool
        """
        if self._ready:
            return self._ready
        retval = super().ready
        if not retval:
            logger.debug("AbstractBroker is not ready for %s", self.kind)
            return False
        retval = self.manifest is not None or self.account is not None
        logger.debug(
            "manifest presence indicates ready=%s for %s",
            retval,
            self.kind,
        )
        if retval:
            self._ready = True
            self.send_broker_ready(broker_ready)
        return self._ready
