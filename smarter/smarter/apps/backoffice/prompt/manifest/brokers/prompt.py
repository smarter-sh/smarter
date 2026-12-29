# pylint: disable=W0718
"""
The broker of the kind Prompt, which lets the cli and the api list, describe and delete chat sessions.

A Prompt is a record of a conversation, which the platform writes. It therefore has a manifest that can be described,
and none that can be applied.
"""

import typing

from django.http import HttpRequest
from rest_framework.serializers import ModelSerializer

from smarter.apps.backoffice.prompt.manifest.models.prompt.const import MANIFEST_KIND
from smarter.apps.backoffice.prompt.manifest.models.prompt.model import SAMPrompt
from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.core.journal.enum import SmarterJournalCliCommands
from smarter.apps.core.journal.http import SmarterJournaledJsonResponse
from smarter.apps.core.manifest.broker import (
    AbstractBroker,
    SAMDependency,
    SAMDependents,
    memoized_dependencies,
)
from smarter.common.const import SMARTER_CHAT_SESSION_KEY_NAME
from smarter.common.utils.decorators import camel_case
from smarter.lib import logging
from smarter.lib.django import waffle
from smarter.lib.manifest.broker import (
    SAMBrokerError,
    SAMBrokerNotFoundError,
    SAMBrokerNotImplementedError,
    SAMBrokerReadOnlyError,
)
from smarter.lib.manifest.enum import (
    SAMKeys,
    SAMMetadataKeys,
    SCLIResponseGet,
    SCLIResponseGetData,
)
from smarter.lib.typing import SmarterDictType


# pylint: disable=W0613
def should_log(level):
    """
    Return whether the module's DEBUG and INFO messages are logged.

    :param level: The message's level, which is ignored.
    :returns: True if the ``PROMPT_LOGGING`` or ``MANIFEST_LOGGING`` waffle switch is on.
    """
    return waffle.switch_is_active(waffle.SmarterWaffleSwitches.PROMPT_LOGGING) or waffle.switch_is_active(
        waffle.SmarterWaffleSwitches.MANIFEST_LOGGING
    )


logger = logging.getSmarterLogger(__name__, condition_func=should_log)

MAX_RESULTS = 1000
"""The most Prompts that :meth:`SAMPromptBroker.get` returns."""


class SAMPromptBrokerError(SAMBrokerError):
    """The base class of the errors of :class:`SAMPromptBroker`."""

    @property
    def get_formatted_err_message(self):
        """
        Return the start of the errors' messages.

        :returns: The text.
        """
        return "Smarter API Prompt Manifest Broker Error"


class PromptSerializer(ModelSerializer):
    """Serializer of the Prompts that :meth:`SAMPromptBroker.get` lists."""

    # pylint: disable=C0115
    class Meta:
        model = Prompt
        fields = ["id", "name", SMARTER_CHAT_SESSION_KEY_NAME, "ip_address", "url", "created_at"]

    def to_representation(self, instance):
        """
        Serialize the Prompt, with its ``id`` as a string.

        :param instance: The Prompt.
        :returns: The serialized Prompt.
        """
        representation = super().to_representation(instance)
        representation["id"] = str(instance.id)
        return representation


class SAMPromptBroker(AbstractBroker[Prompt, Prompt]):
    """
    The broker of the kind Prompt.

    A Prompt is identified by its session key, which is unique. A command that receives only a name, such as
    ``describe``, uses the user's most recent Prompt of that name.

    - ``get``, ``describe``, ``delete`` and ``logs`` work on the chat sessions that the user may read.
    - ``apply`` is refused, because the platform writes the sessions.
    - ``deploy`` and ``undeploy`` are refused, because there is nothing to deploy.

    .. code-block:: python

        broker = SAMPromptBroker(request=request, account=account, name=name)
        response = broker.describe(request)
    """

    # override the base abstract manifest model with the SAMPrompt model
    _manifest: typing.Optional[SAMPrompt] = None
    _pydantic_model: typing.Type[SAMPrompt] = SAMPrompt
    _chat: typing.Optional[Prompt] = None

    def __init__(self, *args, **kwargs) -> None:
        """
        Initialize the broker.

        :param args: Positional arguments of :class:`~smarter.apps.core.manifest.broker.AbstractBroker`.
        :param kwargs: Keyword arguments of the same class, e.g. ``request``, ``account``, ``name`` and ``manifest``.
        """
        super().__init__(*args, **kwargs)
        logger.debug(
            "broker for %s %s is %s.",
            self.kind,
            self.name,
            self.ready_state,
        )

    @property
    def chat_object(self) -> typing.Optional[Prompt]:
        """
        Return the chat session that the broker works on, among those that the user may read.

        It is the one of the manifest's session key, or else the newest one of the broker's name. It is looked up once,
        and then kept.

        :returns: The Prompt, or None if there is none.
        """
        if self._chat:
            return self._chat
        # a manifest identifies its chat session by its session key, which is unique. Without one, as
        # for describe, which receives only a name, the user's most recent Prompt of that name is used.
        prompts = Prompt.objects.with_read_permission_for(self.user)
        session_key = self.manifest.spec.sessionKey if self.manifest else None
        if session_key:
            self._chat = prompts.filter(session_key=session_key).first()
        elif self.name:
            self._chat = prompts.filter(name=self.name).order_by("-created_at").first()

        return self._chat

    def manifest_to_django_orm(self) -> SmarterDictType:
        """
        Return the fields of the Prompt model that the manifest describes.

        :returns: The fields, by name.
        :raises SAMBrokerNotReadyError: If the broker has no manifest.
        :raises SAMPromptBrokerError: If the manifest is of another kind, or its ``spec`` cannot be converted.
        """
        metadata = super().manifest_to_django_orm()
        if not isinstance(self.manifest, SAMPrompt):
            raise SAMPromptBrokerError(
                f"Invalid manifest type for {self.kind} broker: {type(self.manifest)}", thing=self.kind
            )
        # SAMPrompt.spec is the configuration itself; it has no config key.
        config_dump = self.to_snake_case(self.manifest.spec.model_dump())
        if not isinstance(config_dump, dict):
            raise SAMPromptBrokerError(
                f"Failed to convert {self.kind} {self.manifest.metadata.name} config to dict. Got {type(config_dump)}",
                thing=self.kind,
            )
        return {**metadata, **config_dump}

    @camel_case()
    def django_orm_to_manifest_dict(self) -> typing.Optional[SmarterDictType]:
        """
        Return the chat session as a manifest.

        The session key is in it, so it does not belong in a log entry.

        :returns: The manifest, or None if there is no session.
        """
        if not self.chat_object:
            return None
        data = {
            SAMKeys.APIVERSION.value: self.api_version,
            SAMKeys.KIND.value: self.kind,
            SAMKeys.METADATA.value: {
                SAMMetadataKeys.NAME.value: self.chat_object.name,
                SAMMetadataKeys.DESCRIPTION.value: self.chat_object.description,
                SAMMetadataKeys.VERSION.value: self.chat_object.version,
            },
            SAMKeys.SPEC.value: {
                "sessionKey": self.chat_object.session_key,
                "llmclient": self.chat_object.llmclient.name,
                "ipAddress": self.chat_object.ip_address,
                "userAgent": self.chat_object.user_agent,
                "url": self.chat_object.url,
            },
            SAMKeys.STATUS.value: {
                "created": self.chat_object.created_at.isoformat() if self.chat_object.created_at else None,
                "modified": self.chat_object.updated_at.isoformat() if self.chat_object.updated_at else None,
            },
        }
        return data

    ###########################################################################
    # Smarter abstract property implementations
    ###########################################################################
    @property
    def SerializerClass(self) -> typing.Type[PromptSerializer]:
        """
        Return the serializer of the listed Prompts.

        :returns: :class:`PromptSerializer`.
        """
        return PromptSerializer

    @property
    def formatted_class_name(self) -> str:
        """
        Return the broker's name and id, formatted for messages.

        :returns: The name, after the parent class's.
        """
        parent_class = super().formatted_class_name
        return f"{parent_class}.{SAMPromptBroker.__name__}[{id(self)}]"

    ORMMetaModelClass = Prompt
    """The Django ORM model that holds the resource's name and owner: :class:`Prompt`."""

    @property
    def ORMModelClass(self) -> typing.Type[Prompt]:
        """
        Return the broker's Django model.

        :returns: :class:`~smarter.apps.backoffice.prompt.models.Prompt`.
        """
        return Prompt

    @property
    def kind(self) -> str:
        """
        Return the broker's kind.

        :returns: ``Prompt``.
        """
        return MANIFEST_KIND

    @property
    def manifest(self) -> typing.Optional[SAMPrompt]:
        """
        Return the manifest, built from the manifest data on first use.

        :returns: The manifest, or None if the broker has no manifest data.
        :raises SAMPromptBrokerError: If the broker holds a manifest of another kind.
        :raises pydantic.ValidationError: If the data is invalid.
        """
        if self._manifest:
            if not isinstance(self._manifest, SAMPrompt):
                raise SAMPromptBrokerError(
                    f"Invalid manifest type for {self.kind} broker: {type(self._manifest)}",
                    thing=self.kind,
                )
            return self._manifest
        if self.manifest_data is not None:
            sections = self.manifest_sections
            sections[SAMKeys.STATUS.value] = self.manifest_status
            self._manifest = SAMPrompt.model_validate(sections)
        return self._manifest

    ###########################################################################
    # Smarter manifest abstract method implementations
    ###########################################################################
    def example_manifest(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return an example Prompt manifest.

        :param request: The request.
        :param args: Unused positional arguments.
        :param kwargs: Unused keyword arguments.
        :returns: A journaled response whose data is the example manifest.
        """
        command = SmarterJournalCliCommands(self.example_manifest.__name__)
        data = {
            SAMKeys.APIVERSION.value: self.api_version,
            SAMKeys.KIND.value: self.kind,
            SAMKeys.METADATA.value: {
                SAMMetadataKeys.NAME.value: "snake-case-name",
                SAMMetadataKeys.DESCRIPTION.value: "An example Smarter API manifest for a Prompt",
                SAMMetadataKeys.VERSION.value: "1.0.0",
            },
            SAMKeys.SPEC.value: {
                "sessionKey": "dde3dde5e3b97134f5bce5edf26ec05134da71d8485a86dfc9231149aaf0b0af",
                "llmclient": "example-llmclient",
                "ipAddress": "192.168.1.1",
                "userAgent": "Mozilla/5.0",
                "url": "https://example-llmclient.3141-5926-5359.api.example.com/",
            },
        }
        return self.json_response_ok(command=command, data=data)

    def get(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        List the Prompts that the user may read, by session key, or by name and annotation selector.

        :param request: The request.
        :param args: Unused positional arguments.
        :param kwargs: The cli's options: ``session_key``, ``name``, and annotation selectors.
        :returns: A journaled response with the titles and items of up to ``MAX_RESULTS`` Prompts, newest first.
        :raises SAMPromptBrokerError: when a session key matches more than one Prompt, or serializing one fails.
        """
        command = SmarterJournalCliCommands(self.get.__name__)
        session_key: str = kwargs.get(SMARTER_CHAT_SESSION_KEY_NAME, "")
        session_key = self.clean_cli_param(
            param=session_key, param_name=SMARTER_CHAT_SESSION_KEY_NAME, url=self.smarter_build_absolute_uri(request)
        )  # type: ignore

        name = self.clean_cli_param(
            param=kwargs.get(SAMMetadataKeys.NAME.value, None),
            param_name="name",
            url=self.smarter_build_absolute_uri(request),
        )

        items: list[SmarterDictType] = []
        if session_key:
            chats = Prompt.objects.filter(session_key=session_key).with_read_permission_for(self.user)  # type: ignore
            if chats.count() > 1:
                raise SAMPromptBrokerError(
                    f"Multiple Chats found for session_key {session_key}", thing=self.kind, command=command
                )
        else:
            chats = Prompt.objects.with_read_permission_for(self.user)  # type: ignore
            if name:
                chats = chats.filter(name=name)
            chats = self.filter_by_annotation_selector(chats, kwargs)
            chats = chats.order_by("-created_at")[:MAX_RESULTS]
        chats = chats or Prompt.objects.none()

        logger.debug("found %s Chats for account %s", chats.count(), self.account)

        # iterate over the QuerySet and use the manifest controller to create a Pydantic model dump for each Prompt
        for prompt in chats:
            try:
                model_dump = PromptSerializer(prompt).data
                if not model_dump:
                    raise SAMPromptBrokerError(f"Model dump failed for {self.kind} {prompt.id}")  # type: ignore
                camel_cased_model_dump = self.to_camel_case(model_dump)
                items.append(camel_cased_model_dump)
            except Exception as e:
                raise SAMPromptBrokerError(
                    f"Model dump failed for {self.kind} {prompt.id}", thing=self.kind, command=command  # type: ignore
                ) from e
        data: SmarterDictType = {
            SAMKeys.APIVERSION.value: self.api_version,
            SAMKeys.KIND.value: self.kind,
            SAMKeys.METADATA.value: {"count": len(items)},
            SCLIResponseGet.KWARGS.value: kwargs,
            SCLIResponseGet.DATA.value: {
                SCLIResponseGetData.TITLES.value: self.get_model_titles(serializer=PromptSerializer()),
                SCLIResponseGetData.ITEMS.value: items,
            },
        }
        return self.json_response_ok(command=command, data=data)

    def apply(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Refuse to apply a manifest: the platform writes the chat sessions.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: Never returns.
        :raises SAMBrokerReadOnlyError: Always.
        """
        command = SmarterJournalCliCommands(self.apply.__name__)
        raise SAMBrokerReadOnlyError(message="Prompt is a read-only resource", thing=self.kind, command=command)

    def prompt(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return a fixed placeholder chat response that echoes the ``prompt`` keyword argument.

        :param request: The request.
        :param args: Unused positional arguments.
        :param kwargs: The cli's options, with ``prompt``.
        :returns: A journaled response with a placeholder response, the prompt, and a fixed chat id.
        """
        command = SmarterJournalCliCommands(self.prompt.__name__)
        prompt: typing.Optional[str] = kwargs.get("prompt", None)
        data = {"response": "Hello, I am an llmclient!", "prompt": prompt, "chat_id": "1234567890"}
        return self.json_response_ok(command=command, data=data)

    def describe(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return the Prompt as a manifest.

        :param request: The request.
        :param args: Unused positional arguments.
        :param kwargs: Unused keyword arguments.
        :returns: A journaled response whose data is the Prompt's manifest.
        :raises SAMBrokerNotFoundError: when the user has no such Prompt.
        :raises SAMPromptBrokerError: when building the manifest fails.
        """
        command = SmarterJournalCliCommands(self.describe.__name__)
        if self.chat_object:
            try:
                data = self.django_orm_to_manifest_dict()
                return self.json_response_ok(command=command, data=data)
            except Exception as e:
                raise SAMPromptBrokerError(f"Failed to describe {self.kind}", thing=self.kind, command=command) from e
        raise SAMBrokerNotFoundError(f"{self.kind} {self.name} not found", thing=self.kind, command=command)

    @classmethod
    def dependents(cls, instance: Prompt) -> SAMDependents:
        """
        Return the resources that depend on a Prompt.

        Orchestration runs refer to a chat session as history, which is deleted with it, so nothing blocks its deletion.

        :param instance: The Prompt.
        :returns: An empty list.
        """
        return []

    @classmethod
    def references(cls, instance: Prompt) -> SAMDependents:
        """
        Return the resources that a Prompt uses.

        :param instance: The Prompt.
        :returns: Its LLMClient.
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.core.platform.sam.kinds import SAMKinds
        from smarter.apps.frontoffice.llmclient.models import LLMClient

        return [(SAMKinds.LLM_CLIENT.value, LLMClient.objects.filter(pk=instance.llmclient_id))]  # type: ignore[attr-defined]

    @memoized_dependencies
    def dependencies(self) -> typing.List[SAMDependency]:
        """
        Return the resources that depend on the broker's Prompt.

        See :meth:`dependents`.

        :returns: An empty list.
        """
        return []

    def delete(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Delete the Prompt, after checking that nothing depends on it.

        :param request: The request.
        :param args: Unused positional arguments.
        :param kwargs: Unused keyword arguments.
        :returns: A journaled response with empty data.
        :raises SAMBrokerNotFoundError: when the user has no such Prompt.
        :raises SAMPromptBrokerError: when the delete fails.
        """
        command = SmarterJournalCliCommands(self.delete.__name__)
        self.verify_no_dependencies(command)
        if self.chat_object:
            try:
                self.chat_object.delete()
                self._chat = None
                self.cache_invalidations()
                return self.json_response_ok(command=command, data={})
            except Exception as e:
                raise SAMPromptBrokerError(f"Failed to delete {self.kind}", thing=self.kind, command=command) from e
        raise SAMBrokerNotFoundError(f"{self.kind} {self.name} not found", thing=self.kind, command=command)

    def deploy(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Refuse to deploy: a Prompt cannot be deployed.

        :param request: The request.
        :param args: Unused positional arguments.
        :param kwargs: Unused keyword arguments.
        :returns: Never returns.
        :raises SAMBrokerNotImplementedError: always.
        """
        command = SmarterJournalCliCommands(self.deploy.__name__)
        raise SAMBrokerNotImplementedError(message="Deploy not implemented", thing=self.kind, command=command)

    def undeploy(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Refuse to undeploy: a Prompt cannot be undeployed.

        :param request: The request.
        :param args: Unused positional arguments.
        :param kwargs: Unused keyword arguments.
        :returns: Never returns.
        :raises SAMBrokerNotImplementedError: always.
        """
        command = SmarterJournalCliCommands(self.undeploy.__name__)
        raise SAMBrokerNotImplementedError(message="Undeploy not implemented", thing=self.kind, command=command)

    def logs(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return the Prompt's logs, which are always empty.

        :param request: The request.
        :param args: Unused positional arguments.
        :param kwargs: Unused keyword arguments.
        :returns: A journaled response with empty logs.
        :raises SAMBrokerNotFoundError: when the user has no such Prompt.
        """
        command = SmarterJournalCliCommands(self.logs.__name__)
        if self.chat_object:
            return self.json_response_logs()
        raise SAMBrokerNotFoundError(f"{self.kind} {self.name} not found", thing=self.kind, command=command)
