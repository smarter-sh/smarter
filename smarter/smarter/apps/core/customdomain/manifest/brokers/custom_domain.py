# pylint: disable=W0718
"""
Smarter API CustomDomain Manifest handler.

A CustomDomain is a domain name that serves a customer's resources, e.g. its LLMClients, from the
customer's own brand. ``apply`` creates the Smarter resource; ``deploy`` registers the domain
with AWS: a Route53 hosted zone, which the
:func:`~smarter.apps.core.customdomain.tasks.register_custom_domain.register_custom_domain` Celery task creates. Once
the domain is delegated to the zone, its verification creates its certificate issuer, which issues each host on
the domain its own TLS certificate.
"""

import datetime
from typing import List, Optional, Type

from django.db import transaction
from django.http import HttpRequest
from rest_framework.serializers import ModelSerializer

from smarter.apps.core.account.caching import smarter_cached_objects
from smarter.apps.core.customdomain.manifest.models.custom_domain.const import (
    MANIFEST_KIND,
)
from smarter.apps.core.customdomain.manifest.models.custom_domain.metadata import (
    SAMCustomDomainMetadata,
)
from smarter.apps.core.customdomain.manifest.models.custom_domain.model import (
    SAMCustomDomain,
)
from smarter.apps.core.customdomain.manifest.models.custom_domain.spec import (
    SAMCustomDomainSpec,
    SAMCustomDomainSpecConfig,
)
from smarter.apps.core.customdomain.manifest.models.custom_domain.status import (
    SAMCustomDomainStatus,
)
from smarter.apps.core.customdomain.models import CustomDomain, CustomDomainDNS
from smarter.apps.core.customdomain.serializers import CustomDomainListSerializer
from smarter.apps.core.customdomain.signals import broker_ready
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
    __name__, any_switches=[SmarterWaffleSwitches.CUSTOM_DOMAIN_LOGGING, SmarterWaffleSwitches.MANIFEST_LOGGING]
)

MAX_RESULTS = 1000


class SAMCustomDomainBrokerError(SAMBrokerError):
    """Base exception for Smarter API CustomDomain Broker handling."""

    @property
    def get_formatted_err_message(self):
        """Return the error message prefix for CustomDomain broker errors."""
        return "Smarter API CustomDomain Manifest Broker Error"


class SAMCustomDomainBroker(AbstractBroker[CustomDomain, CustomDomain]):
    """
    Broker for :py:class:`SAM <smarter.apps.core.manifest.models.AbstractSAMMetadataBase>` CustomDomain manifests.

    The broker converts between CustomDomain manifests and the
    :class:`~smarter.apps.core.customdomain.models.CustomDomain` Django ORM model, and implements
    the ``smarter`` CLI commands for CustomDomains: ``apply``, ``describe``, ``get``, ``delete``,
    ``deploy`` and ``example_manifest``. ``deploy`` registers the domain with AWS Route53.
    ``undeploy`` is not implemented: Smarter does not delete hosted zones.
    An LLMClient uses a CustomDomain with its ``spec.customDomain``.
    """

    _manifest: Optional[SAMCustomDomain] = None
    _pydantic_model: Type[SAMCustomDomain] = SAMCustomDomain
    deployable = True
    _custom_domain: Optional[CustomDomain] = None
    _name: Optional[str] = None
    _ready: bool = False

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        logger.debug(
            "broker for %s %s is %s.",
            self.kind,
            self.name,
            self.ready_state,
        )

    @property
    def SerializerClass(self) -> Type[ModelSerializer]:
        """The Django ORM model serializer class for the CustomDomain."""
        return CustomDomainListSerializer

    @property
    def ready(self) -> bool:
        """A broker is ready if it has a manifest, or an account."""
        if self._ready:
            return self._ready
        if not super().ready:
            return False
        if self.manifest is not None or self.account is not None:
            self._ready = True
            self.send_broker_ready(broker_ready)
        return self._ready

    @property
    def custom_domain(self) -> Optional[CustomDomain]:
        """The user's CustomDomain with the broker's name, if it exists.

        It is never created here: :meth:`apply` does that.
        """
        if self._custom_domain:
            return self._custom_domain
        if not self.user_profile or not self.name:
            return None
        self._custom_domain = CustomDomain.objects.filter(user_profile=self.user_profile, name=self.name).first()
        return self._custom_domain

    def manifest_to_django_orm(self) -> SmarterDictType:
        """
        Convert the manifest into a dict of Django ORM CustomDomain fields.

        :raises SAMBrokerNotReadyError: If the manifest is not loaded.
        """
        if not self.manifest:
            raise SAMBrokerNotReadyError(f"Manifest not loaded for {self.kind} broker.", thing=self.kind)
        retval = {**super().manifest_to_django_orm()}
        retval["domain_name"] = self.manifest.spec.config.domainName
        return retval

    def django_orm_to_manifest_dict(self) -> Optional[SmarterDictType]:
        """Convert the CustomDomain into a manifest dict, with its status."""
        if not self.account or not self.user_profile:
            raise SAMBrokerNotReadyError(
                f"Account and user profile are required to describe a {self.kind}.", thing=self.kind
            )
        custom_domain = self.custom_domain
        if not custom_domain:
            return None
        meta = SAMCustomDomainMetadata(
            name=custom_domain.name,
            description=custom_domain.description,
            version=custom_domain.version,
            tags=custom_domain.tags_list,
            annotations=custom_domain.annotations,
        )
        spec = SAMCustomDomainSpec(
            sharing=custom_domain.sharing,  # type: ignore[arg-type]
            config=SAMCustomDomainSpecConfig(domainName=custom_domain.domain_name),
        )
        dns_records = [
            f"{record.record_name} {record.record_ttl} {record.record_type} {record.record_value}"
            for record in CustomDomainDNS.objects.filter(custom_domain=custom_domain).order_by("record_name")
        ]
        status = SAMCustomDomainStatus(
            accountNumber=required(self.account.account_number, "account.account_number"),
            username=self.user_profile.user.username,
            recordLocator=custom_domain.record_locator,
            created=required(custom_domain.created_at, "custom_domain.created_at"),
            modified=required(custom_domain.updated_at, "custom_domain.updated_at"),
            awsHostedZoneId=custom_domain.aws_hosted_zone_id or None,
            verificationStatus=custom_domain.verification_status,
            verifiedAt=custom_domain.verified_at,
            verificationMessage=custom_domain.verification_message or None,
            dnsRecords=dns_records,
        )
        model = SAMCustomDomain(apiVersion=self.api_version, kind=self.kind, metadata=meta, spec=spec, status=status)
        return model.model_dump()

    ###########################################################################
    # Smarter abstract property implementations
    ###########################################################################
    @property
    def formatted_class_name(self) -> str:
        """The class name, for logging."""
        return self.formatted_text(f"{SAMCustomDomainBroker.__name__}[{id(self)}]")

    @property
    def kind(self) -> str:
        """The manifest kind: CustomDomain."""
        return MANIFEST_KIND

    @property
    def manifest(self) -> Optional[SAMCustomDomain]:
        """The CustomDomain manifest, as a Pydantic model, from the client's manifest data."""
        if self._manifest:
            if not isinstance(self._manifest, SAMCustomDomain):
                raise SAMCustomDomainBrokerError("Cached manifest is not a SAMCustomDomain instance", thing=self.kind)
            return self._manifest
        if self.manifest_data is not None:
            self._manifest = SAMCustomDomain.model_validate(self.manifest_sections)
        return self._manifest

    ###########################################################################
    # Smarter manifest abstract method implementations
    ###########################################################################
    def cache_invalidations(self) -> None:
        """Invalidate the cached CustomDomain, and the user's cached CustomDomain lists."""
        if self.custom_domain:
            CustomDomain.get_cached_object(pk=self.custom_domain.pk, invalidate=True)
        if self.user_profile:
            CustomDomain.get_cached_objects(user_profile=self.user_profile, invalidate=True)
        return super().cache_invalidations()

    ORMMetaModelClass = CustomDomain
    """The Django ORM model that holds the resource's name and owner: :class:`CustomDomain`."""

    @property
    def ORMModelClass(self) -> Type[CustomDomain]:
        """The ORM model of the CustomDomain: :class:`~smarter.apps.core.customdomain.models.CustomDomain`."""
        return CustomDomain

    def example_manifest(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """Return an example CustomDomain manifest."""
        command = SmarterJournalCliCommands(self.example_manifest.__name__)
        meta_data = SAMCustomDomainMetadata(
            name="example_custom_domain",
            description="Serves the company's LLMClients from llmclients.example.com.",
            version="1.0.0",
            tags=["example"],
            annotations={"smarter.sh/custom-domain/purpose": "example"},
        )
        status = SAMCustomDomainStatus(
            accountNumber=required(
                smarter_cached_objects.smarter_account.account_number, "smarter_account.account_number"
            ),
            username=smarter_cached_objects.smarter_admin.username,
            recordLocator="abc123def456",
            created=datetime.datetime.now(),
            modified=datetime.datetime.now(),
            awsHostedZoneId="Z0123456789ABCDEFGHIJ",
            verificationStatus="Verifying",
            verificationMessage="The NS records of llmclients.example.com are not delegated to Smarter yet.",
            dnsRecords=["llmclients.example.com 172800 NS ns-123.awsdns-45.com."],
        )
        model = SAMCustomDomain(
            apiVersion=self.api_version,
            kind=self.kind,
            metadata=meta_data,
            spec=SAMCustomDomainSpec(config=SAMCustomDomainSpecConfig(domainName="llmclients.example.com")),
            status=status,
        )
        return self.json_response_ok(command=command, data=model.model_dump())

    def get(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """Return the CustomDomains that the user may read, optionally filtered by name."""
        command = SmarterJournalCliCommands(self.get.__name__)
        name = self.clean_cli_param(
            param=kwargs.get(SAMMetadataKeys.NAME.value, None),
            param_name="name",
            url=self.smarter_build_absolute_uri(request),
        )
        if self.user_profile is None:
            raise SAMBrokerNotReadyError("user_profile is not set.")
        custom_domains = CustomDomain.objects.with_read_permission_for(self.user_profile.user)  # type: ignore[attr-defined]
        if name:
            custom_domains = custom_domains.filter(name=name)
        custom_domains = self.filter_by_annotation_selector(custom_domains, kwargs)
        items = [
            self.to_camel_case(CustomDomainListSerializer(custom_domain).data)
            for custom_domain in custom_domains.order_by("name")[:MAX_RESULTS]
        ]
        data = {
            SAMKeys.APIVERSION.value: self.api_version,
            SAMKeys.KIND.value: self.kind,
            SAMMetadataKeys.NAME.value: name,
            SAMKeys.METADATA.value: {"count": len(items)},
            SCLIResponseGet.KWARGS.value: kwargs,
            SCLIResponseGet.DATA.value: {
                SCLIResponseGetData.TITLES.value: self.get_model_titles(serializer=CustomDomainListSerializer()),
                SCLIResponseGetData.ITEMS.value: items,
            },
        }
        return self.json_response_ok(command=command, data=data)

    def apply(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Create or update the CustomDomain from the manifest.

        The domain name of a CustomDomain that is registered, i.e. that has an AWS Route53
        hosted zone, cannot be changed.

        .. note::

            tags are handled separately because they are of type TaggableManager and
            require a different method to set them.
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
        custom_domain = self.custom_domain
        if (
            custom_domain is not None
            and custom_domain.aws_hosted_zone_id
            and custom_domain.domain_name != data["domain_name"]
        ):
            raise SAMCustomDomainBrokerError(
                f"{self.kind} {self.name} is registered as {custom_domain.domain_name}, so its domainName cannot be changed.",
                thing=self.kind,
                command=command,
            )
        with transaction.atomic():
            if custom_domain is None:
                custom_domain = CustomDomain(**data)
            else:
                for key, value in data.items():
                    setattr(custom_domain, key, value)
            try:
                custom_domain.save()
                custom_domain.tags.set(tags)
            except Exception as e:
                raise SAMCustomDomainBrokerError(
                    f"Failed to apply {self.kind} {self.manifest.metadata.name}: {e}", thing=self.kind, command=command
                ) from e
        self._custom_domain = custom_domain
        self.cache_invalidations()
        return self.json_response_ok(command=command, data=self.command_result())

    def prompt(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Not supported: a CustomDomain cannot be prompted.

        :param request: The HTTP request.
        :param args: Positional arguments (unused).
        :param kwargs: Keyword arguments (unused).
        :raises SAMBrokerNotImplementedError: always.
        """
        command = SmarterJournalCliCommands(self.prompt.__name__)
        raise SAMBrokerNotImplementedError(message="Prompt not implemented", thing=self.kind, command=command)

    def describe(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """Return the CustomDomain as a manifest, with its status."""
        command = SmarterJournalCliCommands(self.describe.__name__)
        if self.name is None:
            raise SAMBrokerNotReadyError(f"{self.kind} name property is not set.", thing=self.kind, command=command)
        self._custom_domain = self.readable_by_name(CustomDomain, self.custom_domain)  # type: ignore[assignment]
        if not self._custom_domain:
            raise SAMBrokerNotFoundError(f"{self.kind} {self.name} not found", thing=self.kind, command=command)
        try:
            data = self.django_orm_to_manifest_dict()
        except Exception as e:
            raise SAMCustomDomainBrokerError(
                f"Failed to describe {self.kind} {self.name}: {e}", thing=self.kind, command=command
            ) from e
        return self.json_response_ok(command=command, data=data)

    @classmethod
    def dependents(cls, instance: CustomDomain) -> SAMDependents:
        """Return the LLMClient and the Proxies that use a CustomDomain.

        LLMClient.custom_domain cascades deletes, so a CustomDomain cannot be deleted while
        an LLMClient uses it. A Proxy would lose its custom host, so it cannot be deleted while
        a Proxy uses it either.

        :param instance: The CustomDomain.
        :type instance: CustomDomain
        :return: The LLMClient and the Proxies whose ``custom_domain`` is the CustomDomain.
        :rtype: SAMDependents
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.backoffice.proxy.models import Proxy
        from smarter.apps.core.platform.sam.kinds import SAMKinds
        from smarter.apps.frontoffice.llmclient.models import LLMClient

        return [
            (SAMKinds.LLM_CLIENT.value, LLMClient.objects.filter(custom_domain=instance)),
            (SAMKinds.PROXY.value, Proxy.objects.filter(custom_domain=instance)),
        ]

    @classmethod
    def references(cls, instance: CustomDomain) -> SAMDependents:
        """Return the resources that a Custom Domain uses: none.

        :param instance: The Custom Domain.
        :type instance: CustomDomain
        :return: An empty list.
        :rtype: SAMDependents
        """
        return []

    @memoized_dependencies
    def dependencies(self) -> List[SAMDependency]:
        """Return a broker for the LLMClient and each Proxy that use this CustomDomain.

        A CustomDomain cannot be deleted while an LLMClient or a Proxy uses it: see :meth:`dependents`.

        :return: A broker for the LLMClient and each Proxy whose ``custom_domain`` is this CustomDomain.
        :rtype: List[SAMDependency]
        """
        return self.dependency_brokers_for(self.custom_domain)

    def delete(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """Delete the CustomDomain.

        Refused while an LLMClient uses it. Its AWS Route53 hosted zone, if any, is not deleted.
        """
        command = SmarterJournalCliCommands(self.delete.__name__)
        if self.name is None or not self.custom_domain:
            raise SAMBrokerNotFoundError(f"{self.kind} {self.name} not found", thing=self.kind, command=command)
        self.verify_no_dependencies(command)
        try:
            self.cache_invalidations()
            self.custom_domain.delete()
            self._custom_domain = None
        except Exception as e:
            raise SAMCustomDomainBrokerError(
                f"Failed to delete {self.kind} {self.name}", thing=self.kind, command=command
            ) from e
        return self.json_response_ok(command=command, data={})

    def deploy(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Register the CustomDomain with AWS: queue the register_custom_domain Celery task, which creates its Route53 hosted zone.

        The domain is verified once its NS records, reported in ``status.dnsRecords``, are added to the root
        domain's DNS settings.
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.core.customdomain.tasks.queue import (
            queue_register_custom_domain,
        )

        command = SmarterJournalCliCommands(self.deploy.__name__)
        if self.name is None or not self.custom_domain:
            raise SAMBrokerNotFoundError(f"{self.kind} {self.name} not found", thing=self.kind, command=command)
        if not self.account:
            raise SAMBrokerNotReadyError(f"{self.kind} {self.name} has no account.", thing=self.kind, command=command)
        queue_register_custom_domain(self.account.pk, self.custom_domain.domain_name)
        return self.json_response_ok(
            command=command,
            data={"message": f"{self.kind} {self.name} ({self.custom_domain.domain_name}) is being registered."},
        )

    def undeploy(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Not supported: Smarter does not delete a CustomDomain's hosted zone.

        :param request: The HTTP request.
        :param args: Positional arguments (unused).
        :param kwargs: Keyword arguments (unused).
        :raises SAMBrokerNotImplementedError: always.
        """
        command = SmarterJournalCliCommands(self.undeploy.__name__)
        raise SAMBrokerNotImplementedError(
            message=f"{self.kind} {self.name} undeploy() is not implemented.", thing=self.kind, command=command
        )

    def logs(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return a logs response whose logs are empty: a CustomDomain has no logs.

        :param request: The HTTP request.
        :param args: Positional arguments (unused).
        :param kwargs: Keyword arguments (unused).
        :returns: A successful response whose logs are empty.
        """
        return self.json_response_logs()
