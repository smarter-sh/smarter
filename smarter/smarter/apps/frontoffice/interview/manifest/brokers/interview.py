# pylint: disable=W0718
"""The broker of the Interview kind, which runs the ``smarter`` cli's commands on Interviews and their manifests."""

import datetime
from typing import List, Optional, Type

from django.db import transaction
from django.http import HttpRequest
from rest_framework.serializers import ModelSerializer

from smarter.apps.backoffice.llmtool.signals import broker_ready
from smarter.apps.core.account.caching import smarter_cached_objects
from smarter.apps.core.account.hierarchy.sharing import resolve_by_name_or_none
from smarter.apps.core.journal.enum import SmarterJournalCliCommands
from smarter.apps.core.journal.http import SmarterJournaledJsonResponse
from smarter.apps.core.manifest.broker import (
    AbstractBroker,
    SAMDependency,
    SAMDependents,
    memoized_dependencies,
    rows_with_pk,
)
from smarter.apps.frontoffice.catalog.models import Catalog
from smarter.apps.frontoffice.interview.manifest.enum import (
    SAMInterviewMode,
    SAMInterviewShowAnswers,
    SAMInterviewStepType,
)
from smarter.apps.frontoffice.interview.manifest.models.interview.const import (
    MANIFEST_KIND,
)
from smarter.apps.frontoffice.interview.manifest.models.interview.metadata import (
    SAMInterviewMetadata,
)
from smarter.apps.frontoffice.interview.manifest.models.interview.model import (
    SAMInterview,
)
from smarter.apps.frontoffice.interview.manifest.models.interview.spec import (
    SAMInterviewSpec,
    SAMInterviewSpecQuiz,
    SAMInterviewSpecRule,
    SAMInterviewSpecStep,
)
from smarter.apps.frontoffice.interview.manifest.models.interview.status import (
    SAMInterviewStatus,
)
from smarter.apps.frontoffice.interview.models import Interview
from smarter.apps.frontoffice.interview.serializers import InterviewSerializer
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.manifest.broker import (
    SAMBrokerError,
    SAMBrokerNotFoundError,
    SAMBrokerNotImplementedError,
    SAMBrokerNotReadyError,
)
from smarter.lib.manifest.enum import (
    SAMKeys,
    SAMMetadataKeys,
    SCLIResponseGet,
    SCLIResponseGetData,
)
from smarter.lib.typing import SmarterDictType, required

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.MANIFEST_LOGGING])

MAX_RESULTS = 1000
"""The most Interviews that :meth:`SAMInterviewBroker.get` returns."""


class SAMInterviewBrokerError(SAMBrokerError):
    """Raised when a command on an Interview fails, e.g. because the database refuses its row."""

    @property
    def get_formatted_err_message(self):
        """The heading of the error in the api's response."""
        return "Smarter API Interview Manifest Broker Error"


class SAMInterviewBroker(AbstractBroker[Interview, Interview]):
    """
    Run the cli's commands on Interviews, and convert between their manifests and their Django model.

    It implements ``apply``, ``describe``, ``get``, ``delete`` and ``example_manifest``. An Interview runs inside an
    LLMClient's chat, so ``prompt``, ``deploy`` and ``undeploy`` are refused, and ``logs`` returns no logs.
    """

    _manifest: Optional[SAMInterview] = None
    _pydantic_model: Type[SAMInterview] = SAMInterview
    _interview: Optional[Interview] = None
    _name: Optional[str] = None
    _ready: bool = False

    def __init__(self, *args, **kwargs) -> None:
        """
        Initialize the broker from a manifest, or from the name of an Interview, and log whether it is ready.

        :param args: Passed to :class:`~smarter.apps.core.manifest.broker.AbstractBroker`.
        :param kwargs: Passed to the base class, e.g. ``manifest`` or ``name``.
        """
        super().__init__(*args, **kwargs)
        logger.debug("broker for %s %s is %s.", self.kind, self.name, self.ready_state)

    @property
    def SerializerClass(self) -> Type[ModelSerializer]:
        """The Interview's serializer: :class:`~smarter.apps.frontoffice.interview.serializers.InterviewSerializer`."""
        return InterviewSerializer

    @property
    def ready(self) -> bool:
        """
        Whether the broker can run a command: its base class is ready, and it has a manifest or an account.

        The first time that it is ready, it sends the ``broker_ready`` signal.
        """
        if self._ready:
            return self._ready
        if not super().ready:
            return False
        if self.manifest is not None or self.account is not None:
            self._ready = True
            self.send_broker_ready(broker_ready)
        return self._ready

    @property
    def interview(self) -> Optional[Interview]:
        """The user's Interview with the broker's name, if it exists.

        It is never created here: :meth:`apply` does that.
        """
        if self._interview:
            return self._interview
        if not self.user_profile or not self.name:
            return None
        self._interview = Interview.objects.filter(user_profile=self.user_profile, name=self.name).first()
        return self._interview

    def manifest_to_django_orm(self) -> SmarterDictType:
        """
        Convert the manifest into the fields of an Interview's row.

        ``quiz``, ``order``, ``poll``, ``submit``, ``quote`` and ``steps`` are stored with their manifest names, and
        only with the fields that the manifest sets. So :meth:`django_orm_to_manifest_dict` returns the manifest as it
        was written, and a field that was left out follows its default, even one that a later release changes.

        :returns: The values of the fields, by name, and the tags.
        :raises SAMBrokerNotReadyError: If the manifest is not loaded.
        :raises SAMBrokerNotFoundError: If ``spec.order.catalog`` names a Catalog that the user may not use.
        """
        if not self.manifest:
            raise SAMBrokerNotReadyError(f"Manifest not loaded for {self.kind} broker.", thing=self.kind)
        spec = self.manifest.spec
        quiz = None
        if spec.quiz is not None:
            quiz = spec.quiz.model_dump(mode="json", exclude_unset=True)
        sections: dict[str, Optional[SmarterDictType]] = {}
        for name in ("order", "poll", "submit", "quote"):
            section = getattr(spec, name)
            sections[name] = None
            if section is not None:
                sections[name] = section.model_dump(mode="json", exclude_unset=True)
        steps = []
        for step in spec.steps:
            steps.append(step.model_dump(mode="json", exclude_unset=True))
        retval = {**super().manifest_to_django_orm()}
        retval["mode"] = spec.mode
        retval["start"] = spec.start or ""
        catalog_name = None
        if spec.order is not None:
            catalog_name = spec.order.catalog
        retval["catalog"] = self.resolve_catalog(catalog_name)
        retval["quiz"] = quiz
        retval.update(sections)
        retval["steps"] = steps
        return retval

    def resolve_catalog(self, name: Optional[str]) -> Optional[Catalog]:
        """
        Return the Catalog that ``spec.order.catalog`` names, the nearest that this broker's user may use.

        Their own, else their account's, else that of the nearest account that shares with theirs. See
        :func:`smarter.apps.core.account.hierarchy.sharing.resolve_by_name`.

        :param name: The Catalog's name, or None.
        :returns: The Catalog, or None without a name.
        :raises SAMBrokerNotReadyError: If the broker has no user profile.
        :raises SAMBrokerNotFoundError: If the user may use no Catalog by that name.
        """
        if not name:
            return None
        if not self.user_profile:
            raise SAMBrokerNotReadyError("user_profile is not set.", thing=self.kind)
        catalog: Optional[Catalog] = resolve_by_name_or_none(
            Catalog.objects, name, self.user_profile  # type: ignore[arg-type]
        )
        if catalog is None:
            raise SAMBrokerNotFoundError(
                f"spec.order.catalog: Catalog {name} not found in the account of {self.user_profile}, "
                "or not yours to use.",
                thing=self.kind,
                command=SmarterJournalCliCommands.APPLY,
            )
        return catalog

    def django_orm_to_manifest_dict(self) -> Optional[SmarterDictType]:
        """
        Convert the user's Interview into its manifest, with its read-only ``status``.

        :returns: The manifest as a dict, or None if there is no such Interview.
        :raises SAMBrokerNotReadyError: If the broker has no account or user profile.
        """
        if not self.account or not self.user_profile:
            raise SAMBrokerNotReadyError(
                f"Account and user profile are required to describe a {self.kind}.", thing=self.kind
            )
        interview = self.interview
        if not interview:
            return None
        meta = SAMInterviewMetadata(
            name=interview.name,
            description=interview.description,
            version=interview.version,
            tags=interview.tags_list,
            annotations=interview.annotations,
        )
        quiz = None
        if interview.quiz is not None:
            quiz = SAMInterviewSpecQuiz(**interview.quiz_settings)
        spec = SAMInterviewSpec(
            sharing=interview.sharing,  # type: ignore[arg-type]
            mode=interview.mode,
            start=interview.start or None,
            quiz=quiz,
            order=interview.order,  # type: ignore[arg-type]
            poll=interview.poll,  # type: ignore[arg-type]
            submit=interview.submit,  # type: ignore[arg-type]
            quote=interview.quote,  # type: ignore[arg-type]
            steps=interview.steps,  # type: ignore[arg-type]
        )
        status = SAMInterviewStatus(
            accountNumber=required(self.account.account_number, "account.account_number"),
            username=self.user_profile.user.username,
            recordLocator=interview.record_locator,
            created=required(interview.created_at, "interview.created_at"),
            modified=required(interview.updated_at, "interview.updated_at"),
        )
        model = SAMInterview(apiVersion=self.api_version, kind=self.kind, metadata=meta, spec=spec, status=status)
        return model.model_dump()

    ###########################################################################
    # Smarter abstract property implementations
    ###########################################################################
    @property
    def formatted_class_name(self) -> str:
        """The class name, for logging."""
        return self.formatted_text(f"{SAMInterviewBroker.__name__}[{id(self)}]")

    @property
    def kind(self) -> str:
        """The manifest kind: Interview."""
        return MANIFEST_KIND

    @property
    def manifest(self) -> Optional[SAMInterview]:
        """
        The Interview's manifest as a Pydantic model, or None if the broker was created without one.

        :raises SAMInterviewBrokerError: If the manifest that it already loaded is of another kind.
        """
        if self._manifest:
            if not isinstance(self._manifest, SAMInterview):
                raise SAMInterviewBrokerError("Cached manifest is not a SAMInterview instance", thing=self.kind)
            return self._manifest
        if self.manifest_data is not None:
            self._manifest = SAMInterview.model_validate(self.manifest_sections)
        return self._manifest

    ###########################################################################
    # Smarter manifest abstract method implementations
    ###########################################################################
    def cache_invalidations(self) -> None:
        """Remove the Interview, and its owner's list of Interviews, from the cache."""
        if self.interview:
            Interview.get_cached_object(pk=self.interview.pk, invalidate=True)
        if self.user_profile:
            Interview.get_cached_objects(user_profile=self.user_profile, invalidate=True)
        return super().cache_invalidations()

    ORMMetaModelClass = Interview
    """The Django ORM model that holds the resource's name and owner: :class:`Interview`."""

    @property
    def ORMModelClass(self) -> Type[Interview]:
        """The Django model of an Interview: :class:`~smarter.apps.frontoffice.interview.models.Interview`."""
        return Interview

    def example_manifest(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return an example Interview manifest: a short quiz that asks an easier question after a wrong answer.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: The manifest, in a journaled response.
        """
        command = SmarterJournalCliCommands(self.example_manifest.__name__)
        meta_data = SAMInterviewMetadata(
            name="example_interview",
            description="Checks the basic Python skills that a course requires.",
            version="1.0.0",
            tags=["example", "quiz"],
            annotations={"smarter.sh/interview/purpose": "example"},
        )
        multiple_choice = SAMInterviewStepType.MULTIPLE_CHOICE.value
        steps = [
            SAMInterviewSpecStep(
                name="lists",
                type=multiple_choice,
                prompt="What does len([1, 2, 3]) return?",
                options=["2", "3", "4"],
                correct=["3"],
                next=[
                    SAMInterviewSpecRule(when=["correct"], goTo="explain_loop"),
                    SAMInterviewSpecRule(goTo="lists_easier"),
                ],
            ),
            SAMInterviewSpecStep(
                name="lists_easier",
                type=multiple_choice,
                prompt="Which of these is a list?",
                options=["[1, 2]", "(1, 2)", "{1, 2}"],
                correct=["[1, 2]"],
            ),
            SAMInterviewSpecStep(
                name="explain_loop",
                type=SAMInterviewStepType.TEXT.value,
                prompt="In your own words, what does a for loop do?",
                rubric="Says that it repeats code once for each item.",
                points=2,
            ),
        ]
        quiz = SAMInterviewSpecQuiz(
            passingScore=70,
            showAnswers=SAMInterviewShowAnswers.AT_END.value,
            maxAttempts=3,
            timeLimitMinutes=20,
        )
        status = SAMInterviewStatus(
            accountNumber=required(
                smarter_cached_objects.smarter_account.account_number, "smarter_account.account_number"
            ),
            username=smarter_cached_objects.smarter_admin.username,
            recordLocator="abc123def456",
            created=datetime.datetime.now(),
            modified=datetime.datetime.now(),
        )
        model = SAMInterview(
            apiVersion=self.api_version,
            kind=self.kind,
            metadata=meta_data,
            spec=SAMInterviewSpec(mode=SAMInterviewMode.QUIZ.value, quiz=quiz, steps=steps),
            status=status,
        )
        return self.json_response_ok(command=command, data=model.model_dump())

    def get(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return the Interviews that the user may read, sorted by name.

        :param request: The request.
        :param args: Unused.
        :param kwargs: The command's options: ``name`` returns only the Interview of that name, and an annotation
            selector only those that match it.
        :returns: At most :data:`MAX_RESULTS` Interviews, and the titles of their columns.
        :raises SAMBrokerNotReadyError: If the broker has no user profile.
        """
        command = SmarterJournalCliCommands(self.get.__name__)
        name = self.clean_cli_param(
            param=kwargs.get(SAMMetadataKeys.NAME.value, None),
            param_name="name",
            url=self.smarter_build_absolute_uri(request),
        )
        if self.user_profile is None:
            raise SAMBrokerNotReadyError("user_profile is not set.")
        interviews = Interview.objects.with_read_permission_for(self.user_profile.user)  # type: ignore[attr-defined]
        if name:
            interviews = interviews.filter(name=name)
        interviews = self.filter_by_annotation_selector(interviews, kwargs)
        items = []
        for interview in interviews.order_by("name")[:MAX_RESULTS]:
            item = self.to_camel_case(InterviewSerializer(interview).data)
            items.append(item)
        data = {
            SAMKeys.APIVERSION.value: self.api_version,
            SAMKeys.KIND.value: self.kind,
            SAMMetadataKeys.NAME.value: name,
            SAMKeys.METADATA.value: {"count": len(items)},
            SCLIResponseGet.KWARGS.value: kwargs,
            SCLIResponseGet.DATA.value: {
                SCLIResponseGetData.TITLES.value: self.get_model_titles(serializer=InterviewSerializer()),
                SCLIResponseGetData.ITEMS.value: items,
            },
        }
        return self.json_response_ok(command=command, data=data)

    def apply(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Create or update the user's Interview from the manifest.

        An Interview that the manifest doesn't change isn't saved again. The tags are set after the Interview is saved,
        because they are rows of another table.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: The result of the command.
        :raises SAMBrokerNotReadyError: If the broker has no manifest.
        :raises SAMBrokerNotFoundError: If ``spec.order.catalog`` names a Catalog that the user may not use.
        :raises SAMInterviewBrokerError: If the Interview can't be saved.
        """
        command = SmarterJournalCliCommands(self.apply.__name__)
        if not self.ready or not self.manifest:
            raise SAMBrokerNotReadyError(
                f"{self.kind} {self.name} broker is not ready", thing=self.kind, command=command
            )
        data = self.manifest_to_django_orm()
        tags = data.pop("tags", None) or []
        for field in ("id", "created_at", "updated_at"):
            data.pop(field, None)
        with transaction.atomic():
            interview = self.interview
            if interview is None:
                interview = Interview(**data)
                changed = True
            else:
                changed = bool(self.assign_changed_fields(interview, data))
            changed = changed or self.tags_changed(interview, tags)
            try:
                # an unchanged interview is not saved again: see assign_changed_fields().
                if changed:
                    interview.save()
                    interview.tags.set(tags)
            except Exception as e:
                raise SAMInterviewBrokerError(
                    f"Failed to apply {self.kind} {self.manifest.metadata.name}: {e}", thing=self.kind, command=command
                ) from e
        self._interview = interview
        if changed:
            self.cache_invalidations()
        return self.json_response_ok(command=command, data=self.command_result())

    def prompt(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Refuse the ``prompt`` command: a person takes an Interview by chatting with an LLMClient that uses it.

        :param request: Unused.
        :param args: Unused.
        :param kwargs: Unused.
        :raises SAMBrokerNotImplementedError: Always.
        """
        command = SmarterJournalCliCommands(self.prompt.__name__)
        raise SAMBrokerNotImplementedError(message="Prompt not implemented", thing=self.kind, command=command)

    def describe(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return the manifest of an Interview that the user may read, with its read-only ``status``.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: The manifest, in a journaled response.
        :raises SAMBrokerNotReadyError: If the broker has no name.
        :raises SAMBrokerNotFoundError: If the user may read no Interview of that name.
        :raises SAMInterviewBrokerError: If its row can't be converted into a manifest.
        """
        command = SmarterJournalCliCommands(self.describe.__name__)
        if self.name is None:
            raise SAMBrokerNotReadyError(f"{self.kind} name property is not set.", thing=self.kind, command=command)
        self._interview = self.readable_by_name(Interview, self.interview)  # type: ignore[assignment]
        if not self._interview:
            raise SAMBrokerNotFoundError(f"{self.kind} {self.name} not found", thing=self.kind, command=command)
        try:
            data = self.django_orm_to_manifest_dict()
        except Exception as e:
            raise SAMInterviewBrokerError(
                f"Failed to describe {self.kind} {self.name}: {e}", thing=self.kind, command=command
            ) from e
        return self.json_response_ok(command=command, data=data)

    @classmethod
    def dependents(cls, instance: Interview) -> SAMDependents:
        """
        Return the resources that use an Interview: the LLMClients whose ``spec.config.interview`` names it.

        :param instance: The Interview.
        :returns: The kind LLMClient, with the queryset of the LLMClients.
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.core.platform.sam.kinds import SAMKinds
        from smarter.apps.frontoffice.llmclient.models import LLMClient

        return [(SAMKinds.LLM_CLIENT.value, LLMClient.objects.filter(interview=instance))]

    @classmethod
    def references(cls, instance: Interview) -> SAMDependents:
        """
        Return the resources that an Interview uses: the Catalog that an order's ``order.catalog`` names.

        :param instance: The Interview.
        :returns: The kind Catalog, with a queryset of the Catalog, which is empty for an Interview without one.
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.core.platform.sam.kinds import SAMKinds

        # catalog_id is the column of the catalog foreign key, which Django adds at runtime.
        catalogs = rows_with_pk(Catalog.objects, instance.catalog_id)  # type: ignore[attr-defined]
        return [(SAMKinds.CATALOG.value, catalogs)]

    @memoized_dependencies
    def dependencies(self) -> List[SAMDependency]:
        """
        Return the resources that use this Interview, which ``describe`` reports, and which prevent its deletion.

        :returns: One for each resource of :meth:`dependents`.
        """
        return self.dependency_brokers_for(self.interview)

    def delete(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Delete the user's Interview, with its runs and their answers.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: An empty result.
        :raises SAMBrokerNotFoundError: If the user has no Interview of that name.
        :raises SAMBrokerDependenciesError: If an LLMClient uses the Interview.
        :raises SAMInterviewBrokerError: If the database refuses to delete it.
        """
        command = SmarterJournalCliCommands(self.delete.__name__)
        if self.name is None or not self.interview:
            raise SAMBrokerNotFoundError(f"{self.kind} {self.name} not found", thing=self.kind, command=command)
        self.verify_no_dependencies(command)
        try:
            self.cache_invalidations()
            self.interview.delete()
            self._interview = None
        except Exception as e:
            raise SAMInterviewBrokerError(
                f"Failed to delete {self.kind} {self.name}", thing=self.kind, command=command
            ) from e
        return self.json_response_ok(command=command, data={})

    def deploy(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Refuse the ``deploy`` command: an Interview is available wherever an LLMClient that uses it is deployed.

        :param request: Unused.
        :param args: Unused.
        :param kwargs: Unused.
        :raises SAMBrokerNotImplementedError: Always.
        """
        command = SmarterJournalCliCommands(self.deploy.__name__)
        raise SAMBrokerNotImplementedError(
            message=f"{self.kind} {self.name} deploy() is not implemented.", thing=self.kind, command=command
        )

    def undeploy(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Refuse the ``undeploy`` command: an Interview isn't deployed on its own.

        :param request: Unused.
        :param args: Unused.
        :param kwargs: Unused.
        :raises SAMBrokerNotImplementedError: Always.
        """
        command = SmarterJournalCliCommands(self.undeploy.__name__)
        raise SAMBrokerNotImplementedError(
            message=f"{self.kind} {self.name} undeploy() is not implemented.", thing=self.kind, command=command
        )

    def logs(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return an empty ``logs`` response: Smarter keeps no log for each Interview.

        :param request: Unused.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: The response, without logs.
        """
        return self.json_response_logs()
