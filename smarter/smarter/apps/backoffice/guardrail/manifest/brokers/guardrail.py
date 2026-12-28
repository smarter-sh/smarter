# pylint: disable=W0718,C0302,R0904
"""
The broker of Guardrail manifests, which carries out the cli's commands for the kind.

:class:`SAMGuardrailBroker` converts between a manifest and the
:class:`~smarter.apps.backoffice.guardrail.models.Guardrail` model. The manifest's fields that every strategy has are
columns of the model (:data:`CONFIG_FIELDS`), and those of one strategy are kept together in its ``config`` column
(:data:`STRATEGY_FIELDS`).

.. note::

    **Experimental.** The Guardrail was designed and coded by Claude Code (Anthropic's Claude Opus 5.5), with Lawrence
    McDaniel as co-author. It is experimental, and will be documented.
"""

import datetime
from typing import List, Optional, Type

from django.db import transaction
from django.db.models import Count, Max, Q
from django.http import HttpRequest
from django.utils import timezone
from rest_framework.serializers import ModelSerializer

from smarter.apps.backoffice.guardrail.caching import (
    invalidate_all_cached_guardrails_for_user_profile,
)
from smarter.apps.backoffice.guardrail.manifest.enum import (
    SAMGuardrailAction,
    SAMGuardrailCategory,
    SAMGuardrailDetector,
    SAMGuardrailStage,
    SAMGuardrailStrategy,
)
from smarter.apps.backoffice.guardrail.manifest.models.guardrail.const import (
    MANIFEST_KIND,
)
from smarter.apps.backoffice.guardrail.manifest.models.guardrail.metadata import (
    SAMGuardrailMetadata,
)
from smarter.apps.backoffice.guardrail.manifest.models.guardrail.model import (
    SAMGuardrail,
)
from smarter.apps.backoffice.guardrail.manifest.models.guardrail.spec import (
    SAMGuardrailSpec,
    SAMGuardrailSpecConfig,
)
from smarter.apps.backoffice.guardrail.manifest.models.guardrail.status import (
    SAMGuardrailStatus,
)
from smarter.apps.backoffice.guardrail.models import (
    Guardrail,
    GuardrailDisposition,
    GuardrailEvent,
)
from smarter.apps.backoffice.guardrail.serializers import GuardrailSerializer
from smarter.apps.backoffice.llmtool.signals import broker_ready
from smarter.apps.core.account.caching import smarter_cached_objects
from smarter.apps.core.journal.enum import SmarterJournalCliCommands
from smarter.apps.core.journal.http import SmarterJournaledJsonResponse
from smarter.apps.core.manifest.broker import (
    AbstractBroker,
    SAMDependency,
    SAMDependents,
    memoized_dependencies,
)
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

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.GUARDRAIL_LOGGING, SmarterWaffleSwitches.MANIFEST_LOGGING]
)

MAX_RESULTS = 1000
"""The most Guardrails that the ``get`` command returns."""

STATUS_DAYS = 30
"""The number of days of events that the status reports."""

CONFIG_FIELDS = {
    # manifest spec.config field: Django ORM Guardrail field
    "stage": "stage",
    "category": "category",
    "strategy": "strategy",
    "pattern": "pattern",
    "threshold": "threshold",
    "action": "action",
    "replacement": "replacement",
    "message": "message",
    "severity": "severity",
    "mode": "mode",
    "failClosed": "fail_closed",
    "priority": "priority",
    "isActive": "is_active",
}
"""The spec.config fields that are Guardrail fields."""

STRATEGY_FIELDS = {
    SAMGuardrailStrategy.REGEX.value: ["flags", "normalize"],
    SAMGuardrailStrategy.KEYWORD.value: ["keywords", "caseSensitive", "wholeWord", "normalize"],
    SAMGuardrailStrategy.DETECTOR.value: ["detectors", "normalize"],
    SAMGuardrailStrategy.SEMANTIC.value: ["referenceTexts", "model", "provider"],
    SAMGuardrailStrategy.MODERATION.value: ["categories", "model", "provider"],
    SAMGuardrailStrategy.LLM_JUDGE.value: ["judgePrompt", "model", "provider"],
}
"""The spec.config fields of each strategy, which are stored in the Guardrail's config."""


class SAMGuardrailBrokerError(SAMBrokerError):
    """Base exception for Smarter API Guardrail Broker handling."""

    @property
    def get_formatted_err_message(self):
        """Return the heading of this error's message."""
        return "Smarter API Guardrail Manifest Broker Error"


class SAMGuardrailBroker(AbstractBroker[Guardrail, Guardrail]):
    """
    Broker for :py:class:`SAM <smarter.apps.core.manifest.models.AbstractSAMMetadataBase>` Guardrail manifests.

    The broker converts between Guardrail manifests and the
    :class:`~smarter.apps.backoffice.guardrail.models.Guardrail` Django ORM model, and implements the
    ``smarter`` CLI commands for Guardrails: ``apply``, ``describe``, ``get``, ``delete`` and
    ``example_manifest``. Guardrails are not deployed, so ``deploy`` and ``undeploy`` are not
    implemented. LLMClients and Proxies use Guardrails by listing them in their ``spec.guardrails``.
    """

    _manifest: Optional[SAMGuardrail] = None
    _pydantic_model: Type[SAMGuardrail] = SAMGuardrail
    _guardrail: Optional[Guardrail] = None
    _name: Optional[str] = None
    _ready: bool = False

    def __init__(self, *args, **kwargs) -> None:
        """
        Initialize the broker, and log at DEBUG whether it is ready.

        :param args: The positional arguments of :class:`~smarter.apps.core.manifest.broker.AbstractBroker`.
        :param kwargs: Its keyword arguments, e.g. ``name`` or ``manifest``.
        """
        super().__init__(*args, **kwargs)
        logger.debug(
            "broker for %s %s is %s.",
            self.kind,
            self.name,
            self.ready_state,
        )

    @property
    def SerializerClass(self) -> Type[ModelSerializer]:
        """Return the Django ORM model serializer class for the Guardrail."""
        return GuardrailSerializer

    @property
    def ready(self) -> bool:
        """
        Return whether the broker can carry out a command: it has a manifest, or an account.

        The first time that it is, it sends the ``broker_ready`` signal.

        :returns: True if it can.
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
    def guardrail(self) -> Optional[Guardrail]:
        """
        Return the user's Guardrail with the broker's name, if it exists.

        It is never created here: :meth:`apply` does that.
        """
        if self._guardrail:
            return self._guardrail
        if not self.user_profile or not self.name:
            return None
        self._guardrail = Guardrail.objects.filter(user_profile=self.user_profile, name=self.name).first()
        return self._guardrail

    def manifest_to_django_orm(self) -> SmarterDictType:
        """
        Convert the manifest into the fields of a Guardrail.

        The strategy's fields, e.g. ``keywords`` or ``judgePrompt``, are stored in ``config``, with their manifest
        names. The other strategies' fields are not stored.

        :returns: The model's fields, by name.
        :raises SAMBrokerNotReadyError: If the manifest is not loaded.
        """
        if not self.manifest:
            raise SAMBrokerNotReadyError(f"Manifest not loaded for {self.kind} broker.", thing=self.kind)
        config = self.manifest.spec.config
        retval = {**super().manifest_to_django_orm()}
        for manifest_field, orm_field in CONFIG_FIELDS.items():
            retval[orm_field] = getattr(config, manifest_field)
        retval["config"] = {field: getattr(config, field) for field in STRATEGY_FIELDS.get(config.strategy, [])}
        return retval

    def status_for(self, guardrail: Guardrail) -> SmarterDictType:
        """
        Return the counts of a Guardrail's events of the last :data:`STATUS_DAYS` days, for its status.

        The LLMClients and Proxies that use it are reported in ``status.dependencies``.

        :param guardrail: The Guardrail.
        :returns: ``triggered``, ``blocked``, ``errors`` and ``lastTriggered``.
        """
        since = timezone.now() - datetime.timedelta(days=STATUS_DAYS)
        counts = GuardrailEvent.objects.filter(guardrail=guardrail, created_at__gte=since).aggregate(
            triggered=Count("id", filter=~Q(disposition=GuardrailDisposition.ERROR)),
            blocked=Count("id", filter=Q(disposition=GuardrailDisposition.BLOCKED)),
            errors=Count("id", filter=Q(disposition=GuardrailDisposition.ERROR)),
            last=Max("created_at", filter=~Q(disposition=GuardrailDisposition.ERROR)),
        )
        return {
            "triggered": counts["triggered"],
            "blocked": counts["blocked"],
            "errors": counts["errors"],
            "lastTriggered": counts["last"],
        }

    def django_orm_to_manifest_dict(self) -> Optional[SmarterDictType]:
        """
        Convert the Guardrail into a manifest, with its status.

        :returns: The manifest, or None if there is no such Guardrail.
        :raises SAMBrokerNotReadyError: If the broker has no account or user profile.
        """
        if not self.account or not self.user_profile:
            raise SAMBrokerNotReadyError(
                f"Account and user profile are required to describe a {self.kind}.", thing=self.kind
            )
        guardrail = self.guardrail
        if not guardrail:
            return None
        config_data = {
            manifest_field: getattr(guardrail, orm_field) for manifest_field, orm_field in CONFIG_FIELDS.items()
        }
        config_data.update(guardrail.settings)
        meta = SAMGuardrailMetadata(
            name=guardrail.name,
            description=guardrail.description,
            version=guardrail.version,
            tags=guardrail.tags_list,
            annotations=guardrail.annotations,
        )
        spec = SAMGuardrailSpec(
            sharing=guardrail.sharing,  # type: ignore[arg-type]
            config=SAMGuardrailSpecConfig(**config_data),
        )
        status = SAMGuardrailStatus(
            accountNumber=required(self.account.account_number, "account.account_number"),
            username=self.user_profile.user.username,
            recordLocator=guardrail.record_locator,
            created=required(guardrail.created_at, "guardrail.created_at"),
            modified=required(guardrail.updated_at, "guardrail.updated_at"),
            **self.status_for(guardrail),
        )
        model = SAMGuardrail(apiVersion=self.api_version, kind=self.kind, metadata=meta, spec=spec, status=status)
        return model.model_dump()

    ###########################################################################
    # Smarter abstract property implementations
    ###########################################################################
    @property
    def formatted_class_name(self) -> str:
        """Return the class name, for logging."""
        return self.formatted_text(f"{SAMGuardrailBroker.__name__}[{id(self)}]")

    @property
    def kind(self) -> str:
        """Return the manifest kind: Guardrail."""
        return MANIFEST_KIND

    @property
    def manifest(self) -> Optional[SAMGuardrail]:
        """
        Return the manifest, as a Pydantic model.

        :returns: The manifest, validated the first time that it is read, or None if the broker was given no manifest
            data.
        :raises SAMGuardrailBrokerError: If the cached manifest is of another kind.
        """
        if self._manifest:
            if not isinstance(self._manifest, SAMGuardrail):
                raise SAMGuardrailBrokerError("Cached manifest is not a SAMGuardrail instance", thing=self.kind)
            return self._manifest
        if self.manifest_data is not None:
            self._manifest = SAMGuardrail.model_validate(self.manifest_sections)
        return self._manifest

    ###########################################################################
    # Smarter manifest abstract method implementations
    ###########################################################################
    def cache_invalidations(self) -> None:
        """Invalidate the cached Guardrail, and the user's cached Guardrail lists."""
        if self.guardrail:
            Guardrail.get_cached_object(pk=self.guardrail.pk, invalidate=True)
        if self.user_profile:
            Guardrail.get_cached_objects(user_profile=self.user_profile, invalidate=True)
            invalidate_all_cached_guardrails_for_user_profile(self.user_profile)
        return super().cache_invalidations()

    ORMMetaModelClass = Guardrail
    """The Django ORM model that holds the resource's name and owner: :class:`Guardrail`."""

    @property
    def ORMModelClass(self) -> Type[Guardrail]:
        """Return the Django model of a Guardrail: :class:`~smarter.apps.backoffice.guardrail.models.Guardrail`."""
        return Guardrail

    def example_manifest(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return an example manifest, of a guardrail that redacts personal data from the user's message.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: The manifest.
        """
        command = SmarterJournalCliCommands(self.example_manifest.__name__)
        meta_data = SAMGuardrailMetadata(
            name="example_guardrail",
            description="Redacts credit card numbers and social security numbers from the user's message.",
            version="1.0.0",
            tags=["example", "pii"],
            annotations={"smarter.sh/guardrail/purpose": "example"},
        )
        config = SAMGuardrailSpecConfig(
            stage=SAMGuardrailStage.INPUT.value,
            category=SAMGuardrailCategory.PII.value,
            strategy=SAMGuardrailStrategy.DETECTOR.value,
            detectors=[SAMGuardrailDetector.CREDIT_CARD.value, SAMGuardrailDetector.US_SSN.value],
            action=SAMGuardrailAction.REDACT.value,
            replacement="[REDACTED {label}]",
            severity=4,
            priority=10,
        )
        status = SAMGuardrailStatus(
            accountNumber=required(
                smarter_cached_objects.smarter_account.account_number, "smarter_account.account_number"
            ),
            username=smarter_cached_objects.smarter_admin.username,
            recordLocator="abc123def456",
            created=datetime.datetime.now(),
            modified=datetime.datetime.now(),
        )
        model = SAMGuardrail(
            apiVersion=self.api_version,
            kind=self.kind,
            metadata=meta_data,
            spec=SAMGuardrailSpec(config=config),
            status=status,
        )
        return self.json_response_ok(command=command, data=model.model_dump())

    def get(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return the Guardrails that the user may read, in the order in which they run.

        :param request: The request.
        :param args: Unused.
        :param kwargs: The command's options: ``name``, to return one, and an annotation selector.
        :returns: At most :data:`MAX_RESULTS` Guardrails, with the titles of their columns.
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
        guardrails = Guardrail.objects.with_read_permission_for(self.user_profile.user)  # type: ignore[attr-defined]
        if name:
            guardrails = guardrails.filter(name=name)
        guardrails = self.filter_by_annotation_selector(guardrails, kwargs)
        items = [
            self.to_camel_case(GuardrailSerializer(guardrail).data)
            for guardrail in guardrails.order_by("priority", "name")[:MAX_RESULTS]
        ]
        data = {
            SAMKeys.APIVERSION.value: self.api_version,
            SAMKeys.KIND.value: self.kind,
            SAMMetadataKeys.NAME.value: name,
            SAMKeys.METADATA.value: {"count": len(items)},
            SCLIResponseGet.KWARGS.value: kwargs,
            SCLIResponseGet.DATA.value: {
                SCLIResponseGetData.TITLES.value: self.get_model_titles(serializer=GuardrailSerializer()),
                SCLIResponseGetData.ITEMS.value: items,
            },
        }
        return self.json_response_ok(command=command, data=data)

    def apply(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Create or update the Guardrail from the manifest.

        A Guardrail that the manifest doesn't change is not saved. The tags are set after the Guardrail is saved,
        because they are rows of their own.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: The result of the command.
        :raises SAMBrokerNotReadyError: If the broker has no manifest.
        :raises SAMGuardrailBrokerError: If the Guardrail can't be saved.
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
            guardrail = self.guardrail
            if guardrail is None:
                guardrail = Guardrail(**data)
                changed = True
            else:
                changed = bool(self.assign_changed_fields(guardrail, data))
            changed = changed or self.tags_changed(guardrail, tags)
            try:
                # an unchanged guardrail is not saved again: see assign_changed_fields().
                if changed:
                    guardrail.save()
                    guardrail.tags.set(tags)
            except Exception as e:
                raise SAMGuardrailBrokerError(
                    f"Failed to apply {self.kind} {self.manifest.metadata.name}: {e}", thing=self.kind, command=command
                ) from e
        self._guardrail = guardrail
        if changed:
            self.cache_invalidations()
        return self.json_response_ok(command=command, data=self.command_result())

    def prompt(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Refuse the ``prompt`` command: Guardrails cannot be prompted.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: Never.
        :raises SAMBrokerNotImplementedError: Always.
        """
        command = SmarterJournalCliCommands(self.prompt.__name__)
        raise SAMBrokerNotImplementedError(message="Prompt not implemented", thing=self.kind, command=command)

    def describe(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return the Guardrail as a manifest, with its status.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: The manifest. A Guardrail that the user doesn't own is found if it is shared with them.
        :raises SAMBrokerNotReadyError: If the command names no Guardrail.
        :raises SAMBrokerNotFoundError: If there is no such Guardrail that the user may read.
        :raises SAMGuardrailBrokerError: If the Guardrail can't be converted into a manifest.
        """
        command = SmarterJournalCliCommands(self.describe.__name__)
        if self.name is None:
            raise SAMBrokerNotReadyError(f"{self.kind} name property is not set.", thing=self.kind, command=command)
        self._guardrail = self.readable_by_name(Guardrail, self.guardrail)  # type: ignore[assignment]
        if not self._guardrail:
            raise SAMBrokerNotFoundError(f"{self.kind} {self.name} not found", thing=self.kind, command=command)
        try:
            data = self.django_orm_to_manifest_dict()
        except Exception as e:
            raise SAMGuardrailBrokerError(
                f"Failed to describe {self.kind} {self.name}: {e}", thing=self.kind, command=command
            ) from e
        return self.json_response_ok(command=command, data=data)

    @classmethod
    def dependents(cls, instance: Guardrail) -> SAMDependents:
        """Return the LLMClients and Proxies that use a Guardrail.

        :param instance: The Guardrail.
        :returns: The LLMClients and Proxies that list it in their ``spec.guardrails``.
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.backoffice.proxy.models import Proxy, ProxyGuardrails
        from smarter.apps.core.platform.sam.kinds import SAMKinds
        from smarter.apps.frontoffice.llmclient.models import (
            LLMClient,
            LLMClientGuardrails,
        )

        llmclients = LLMClient.objects.filter(
            id__in=LLMClientGuardrails.objects.filter(guardrail=instance).values("llmclient_id")
        )
        proxies = Proxy.objects.filter(id__in=ProxyGuardrails.objects.filter(guardrail=instance).values("proxy_id"))
        return [(SAMKinds.LLM_CLIENT.value, llmclients), (SAMKinds.PROXY.value, proxies)]

    @classmethod
    def has_dependents(cls, instance: Guardrail) -> bool:
        """Return True if an LLMClient or a Proxy uses a Guardrail, in one query.

        A resource list asks this for every row that it shows, so the two kinds of :meth:`dependents` are
        asked in one ``EXISTS``, rather than one each.

        :param instance: The Guardrail.
        :returns: Whether an LLMClient or a Proxy lists it in its ``spec.guardrails``.
        """
        if instance.pk is None:
            return False
        used = Q(llmclient_guardrails__isnull=False) | Q(proxy_guardrails__isnull=False)
        retval = Guardrail.objects.filter(pk=instance.pk).filter(used).exists()
        return retval

    @classmethod
    def references(cls, instance: Guardrail) -> SAMDependents:
        """Return the resources that a Guardrail uses: the Provider that its ``spec.config.provider`` names.

        :param instance: The Guardrail.
        :returns: Its Provider, if it names one.
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.backoffice.provider.manifest.brokers.provider import (
            SAMProviderBroker,
        )
        from smarter.apps.core.platform.sam.kinds import SAMKinds

        provider_name = str((instance.config or {}).get("provider") or "")
        if not provider_name:
            return []
        return [(SAMKinds.PROVIDER.value, SAMProviderBroker.providers_named(provider_name, instance.user_profile))]

    @memoized_dependencies
    def dependencies(self) -> List[SAMDependency]:
        """Return brokers for the LLMClients and Proxies that use this Guardrail.

        :returns: A broker for each LLMClient and Proxy that lists this Guardrail in its ``spec.guardrails``.
        """
        return self.dependency_brokers_for(self.guardrail)

    def delete(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Delete the Guardrail, unless an LLMClient or a Proxy uses it.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: An empty result.
        :raises SAMBrokerNotFoundError: If the user owns no such Guardrail.
        :raises SAMGuardrailBrokerError: If the Guardrail can't be deleted.
        """
        command = SmarterJournalCliCommands(self.delete.__name__)
        if self.name is None or not self.guardrail:
            raise SAMBrokerNotFoundError(f"{self.kind} {self.name} not found", thing=self.kind, command=command)
        self.verify_no_dependencies(command)
        try:
            self.cache_invalidations()
            self.guardrail.delete()
            self._guardrail = None
        except Exception as e:
            raise SAMGuardrailBrokerError(
                f"Failed to delete {self.kind} {self.name}", thing=self.kind, command=command
            ) from e
        return self.json_response_ok(command=command, data={})

    def deploy(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Refuse the ``deploy`` command: Guardrails are not deployed.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: Never.
        :raises SAMBrokerNotImplementedError: Always.
        """
        command = SmarterJournalCliCommands(self.deploy.__name__)
        raise SAMBrokerNotImplementedError(
            message=f"{self.kind} {self.name} deploy() is not implemented.", thing=self.kind, command=command
        )

    def undeploy(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Refuse the ``undeploy`` command: Guardrails are not deployed.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: Never.
        :raises SAMBrokerNotImplementedError: Always.
        """
        command = SmarterJournalCliCommands(self.undeploy.__name__)
        raise SAMBrokerNotImplementedError(
            message=f"{self.kind} {self.name} undeploy() is not implemented.", thing=self.kind, command=command
        )

    def logs(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return a ``logs`` response whose logs are empty: Guardrails have no logs.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: An ok response with empty logs.
        """
        return self.json_response_logs()
