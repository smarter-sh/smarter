# pylint: disable=W0718
"""
The second part of the LLMClient broker: the conversion between a manifest and the Django ORM.

It also defines the broker's ``manifest`` and ``ready`` properties, which depend on the conversion.
"""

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
    The conversion between an LLMClient manifest and its Django ORM rows, in both directions.

    :meth:`manifest_to_django_orm` converts the manifest's ``spec.config`` to the fields of the LLMClient, which
    :meth:`~LLMClientBrokerCommands.apply` writes. Each optional section, such as ``authentication`` or ``media``, has a
    ``*_to_django_orm`` method that validates what Pydantic can't, e.g. that a Provider lists the model that the
    manifest names.

    :meth:`django_orm_to_manifest` converts the LLMClient, and the links to the resources that it uses, back to a
    manifest, and :meth:`django_orm_to_manifest_dict` to the dict that ``describe`` returns.

    :attr:`manifest` is the manifest that the client sent, or else that of the LLMClient in the database, and
    :attr:`ready` tells whether the broker can process commands.

    It extends :class:`LLMClientBrokerIdentity`, and :class:`LLMClientBrokerRelations` extends it.
    """

    def manifest_to_django_orm(self) -> SmarterDictType:
        """
        Convert the manifest to the fields of the LLMClient.

        The keys of ``spec.config.prompt`` are converted from camelCase to snake_case, and are fields of their own. The
        other sections are stored as JSON with their camelCase keys, except ``authentication``, ``feedback``,
        ``interview`` and ``agents``, which are stored in fields of their own too.

        A manifest without ``deployed`` leaves the field out, so that applying the manifest of a deployed LLMClient
        again doesn't undeploy it.

        :returns: The fields, by name, with those of the manifest's metadata.
        :raises SAMBrokerNotReadyError: If the broker has no manifest or no user profile.
        :raises SAMBrokerNotFoundError: If the manifest names a Secret or an Interview that the user may not use.
        :raises SAMLLMClientBrokerError: If a section cannot be converted, or is not valid for this LLMClient.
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
        # a manifest can contain personal data, e.g. in its system prompt, so only its name is logged.
        logger.debug("converted the manifest of %s to Django ORM fields", self.manifest.metadata.name)

        return retval

    def resolve_authentication_secret(self, name: Optional[str]) -> Optional[Secret]:
        """
        Return the Secret that ``spec.config.authentication.secret`` names.

        It must be the user's own, or one of their account's that they may use: see
        :func:`~smarter.apps.core.secret.utils.resolve_secret`.

        :param name: The name of the Secret, or None.
        :returns: The Secret, or None if there is no name.
        :raises SAMBrokerNotReadyError: If the broker has no user profile.
        :raises SAMBrokerNotFoundError: If there is no such Secret.
        :raises SAMLLMClientBrokerError: If its value is too short to sign tokens securely.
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
        Return the Interview that ``spec.config.interview`` names, from the nearest scope that has one.

        See :class:`LLMClientBrokerRelations` for the order of the scopes.

        :param name: The name of the Interview, or None.
        :returns: The Interview, or None if there is no name.
        :raises SAMBrokerNotReadyError: If the broker has no user profile.
        :raises SAMBrokerNotFoundError: If the user may use no Interview with this name.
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
        Convert the manifest's ``spec.config.authentication`` to the LLMClient's fields.

        Without the section, every chat session is anonymous.

        :returns: The fields, by name.
        :raises SAMBrokerNotFoundError: If the section names a Secret that the user may not use.
        :raises SAMLLMClientBrokerError: If the value of the Secret is too short.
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
        Convert an LLMClient's authentication fields to the manifest's ``spec.config.authentication``.

        The result is not validated, so that an LLMClient whose Secret was deleted can still be described, and
        corrected.

        :param llmclient: The LLMClient.
        :returns: The section, or None if every chat session is anonymous.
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
        Convert the manifest's ``spec.config.feedback`` to the LLMClient's fields.

        Without the section, feedback is turned off.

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
        Convert an LLMClient's feedback fields to the manifest's ``spec.config.feedback``.

        :param llmclient: The LLMClient.
        :returns: The section, or None if the chat doesn't ask for feedback.
        """
        if not llmclient.feedback_buttons and not llmclient.feedback_swipe:
            return None
        return SAMLLMClientSpecConfigFeedback(buttons=llmclient.feedback_buttons, swipe=llmclient.feedback_swipe)

    def experiment_to_django_orm(self) -> Optional[SmarterDictType]:
        """
        Convert the manifest's ``spec.config.experiment`` to the LLMClient's ``experiment`` field.

        Without the section, the experiment ends. Its results are kept with the chat sessions, which record the name of
        the experiment.

        :returns: The section as JSON, without the settings that it leaves out, or None if there is none.
        """
        experiment = self.manifest.spec.config.experiment if self.manifest else None
        if experiment is None:
            return None
        experiment_json = experiment.model_dump(mode="json", exclude_none=True)
        return experiment_json

    def profile_to_django_orm(self) -> Optional[SmarterDictType]:
        """
        Convert the manifest's ``spec.config.profile`` to the LLMClient's ``profile`` field.

        Without the section, no visitor is profiled. Existing profiles are kept until their retention period ends, or
        their visitors ask to be forgotten.

        :returns: The section as JSON, or None if there is none.
        """
        profile: Optional[SAMLLMClientSpecConfigProfile] = self.manifest.spec.config.profile if self.manifest else None
        if profile is None:
            return None
        profile_json = profile.model_dump(mode="json")
        return profile_json

    def memory_to_django_orm(self) -> Optional[SmarterDictType]:
        """
        Convert the manifest's ``spec.config.memory`` to the LLMClient's ``memory`` field.

        Without the section, nothing more is remembered. Existing memories are kept until their retention period ends,
        or their visitors ask to be forgotten.

        :returns: The section as JSON, or None if there is none.
        """
        memory: Optional[SAMLLMClientSpecConfigMemory] = self.manifest.spec.config.memory if self.manifest else None
        if memory is None:
            return None
        memory_json = memory.model_dump(mode="json")
        return memory_json

    def approval_to_django_orm(self) -> Optional[SmarterDictType]:
        """
        Convert the manifest's ``spec.config.approval`` to the LLMClient's ``approval`` field.

        Each approver must be a user of the account, because nobody could decide a request whose approver doesn't exist.

        :returns: The section as JSON, or None if there is none and the defaults apply.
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
        Convert the manifest's ``spec.config.actions`` to the LLMClient's ``actions`` field.

        The Slack channel must be one of the platform's ``SMARTER_SUBSYSTEM_SLACK_ACTION_CHANNELS``. The bot token
        belongs to the platform, so its operator decides where LLMs may post.

        :returns: The section as JSON, or None if the LLM may take no actions.
        :raises SAMLLMClientBrokerError: If the platform doesn't allow the Slack channel.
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
        Convert the manifest's ``spec.config.media`` to the LLMClient's ``media`` field.

        ``images``, ``speech`` and ``transcription`` each use a Provider, by default that of the LLMClient, which
        :meth:`verify_media_model` checks. ``attachments`` uses none.

        :returns: The section as JSON, or None if there is none.
        :raises SAMLLMClientBrokerError: If a Provider can't be used, or doesn't list the model.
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
        Verify that a Provider can produce one kind of media with a model.

        :param kind: ``images``, ``speech`` or ``transcription``, for the error message.
        :param provider_name: The name of the Provider.
        :param model: The name of the model.
        :raises SAMLLMClientBrokerError: If there is no active Provider of that name that the user may read, it doesn't
            implement OpenAI's API, or it doesn't list the model.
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
        Convert the manifest's ``spec.config.compaction`` to the LLMClient's ``compaction`` field.

        The ``model`` that writes the summaries must be one that the LLMClient's own Provider lists, because the
        summaries are requested from that Provider.

        :returns: The section as JSON, or None if there is none and the defaults apply.
        :raises SAMLLMClientBrokerError: If the Provider doesn't list the model.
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
        Verify that the LLMClient's Provider lists the model that writes its summaries.

        :param provider_name: The name of the Provider, or None for the platform's default.
        :param model: The name of the model.
        :raises SAMLLMClientBrokerError: If the active Provider of that name that the owner may read doesn't list the
            model, or there is no such Provider.
        """
        # imported here, because the provider app's modules import the llmclient app's.
        # pylint: disable=import-outside-toplevel
        from smarter.apps.backoffice.provider.manifest.brokers.provider import (
            SAMProviderBroker,
        )
        from smarter.apps.backoffice.provider.models import ProviderModel

        providers = SAMProviderBroker.providers_named(provider_name, self.user_profile)
        if provider_name is None:
            provider_name = smarter_settings.llm_default_provider
        models = ProviderModel.objects.filter(provider__in=providers, name=model)
        if not models.exists():
            raise SAMLLMClientBrokerError(
                f"spec.config.compaction.model: Provider {provider_name} doesn't list the model {model}. The "
                "summaries are written through the LLMClient's own Provider: name one of its models.",
                thing=self.kind,
            )

    def agents_max_per_conversation(self) -> Optional[int]:
        """
        Return the LLMClient's ``agents_max_per_conversation`` field, from the manifest's ``spec.config.agents``.

        The LLMClients that the section lists are linked by :meth:`LLMClientBrokerRelations._apply_agents`.

        :returns: The section's ``maxPerConversation``, or None if there is no section.
        """
        agents = self.manifest.spec.config.agents if self.manifest else None
        if agents is None:
            return None
        return agents.maxPerConversation

    @staticmethod
    def agents_to_manifest(llmclient: LLMClient) -> Optional[SAMLLMClientSpecConfigAgents]:
        """
        Convert an LLMClient's links to its agents to the manifest's ``spec.config.agents``.

        An agent that belongs to another account is listed with its ``accountNumber``, as in the manifest that linked
        it.

        :param llmclient: The LLMClient.
        :returns: The section, or None if the LLMClient has no agents.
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
        Return the usernames that do not belong to users of the broker's account.

        :param usernames: The approvers in the manifest.
        :returns: The unknown usernames, in the order of the manifest.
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

    def django_orm_to_manifest_dict(self) -> Optional[SmarterDictType]:
        """
        Convert the LLMClient, and the links to the resources that it uses, to a manifest's dict.

        The keys of the manifest's models are camelCase already. The dict isn't converted with ``to_camel_case()``,
        which would also convert the names in lists, such as ``spec.plugins``.

        :returns: The dump of :meth:`django_orm_to_manifest`, or None if there is no LLMClient.
        """
        manifest = self.django_orm_to_manifest()
        if manifest is None:
            return None
        return manifest.model_dump()

    def django_orm_to_manifest(self) -> Optional[SAMLLMClient]:
        """
        Convert the LLMClient, and the links to the resources that it uses, to a manifest.

        The names of the linked resources become the lists in ``spec``, and the ``status`` contains the LLMClient's
        owner, hosts and URLs. ``subdomain`` and ``customDomain`` are left out of ``spec.config.prompt``, because
        ``apply`` refuses a manifest that sets them. The ``customUrl`` of the ``status`` contains the custom domain.

        :returns: The manifest, or None if there is no LLMClient.
        :raises SAMBrokerNotReadyError: If the broker has no account or no user profile.
        :raises SAMLLMClientBrokerError: If the LLMClient cannot be converted to a dict.
        :raises pydantic.ValidationError: If the stored settings are not valid for the manifest's models.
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
        # foreign keys, whose values are primary keys. Neither can be set by apply.
        llmclient_dict.pop("subdomain", None)
        llmclient_dict.pop("customDomain", None)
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

        # a manifest can contain personal data, e.g. in its system prompt, so only its name is logged.
        logger.debug("converted LLMClient %s to a manifest", self.llmclient.name)
        return model

    @property
    def manifest(self) -> Optional[SAMLLMClient]:
        """
        The manifest, which is built once, and then kept.

        It is built from the manifest data that the client sent, and validated as a client's manifest, so that its image
        URLs, for example, must respond (:func:`~smarter.apps.core.manifest.models.client_manifest_validation`). If
        there are no manifest data, it is converted from the LLMClient that the broker already read, with
        :meth:`django_orm_to_manifest`.

        :returns: The manifest, or None if there are neither manifest data nor an LLMClient.
        :raises SAMLLMClientBrokerError: If the manifest that was kept is not a :class:`SAMLLMClient`.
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
            self._manifest = self.django_orm_to_manifest()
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
        Whether the broker can process commands.

        The abstract broker must be ready, and there must be a manifest or an account. The ``broker_ready`` signal is
        sent when the value first becomes true, and the value is then kept.

        :returns: True if the broker is ready.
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
