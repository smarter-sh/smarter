# pylint: disable=W0718
"""
The CustomDomain broker: how the ``smarter`` CLI's commands act on a custom domain.

A CustomDomain is a domain that an organization delegates to Smarter, so that its LLMClients and Proxies have hosts
under its own name. The organization describes it with a manifest, and :class:`SAMCustomDomainBroker` carries out the
CLI's commands on it.

**How it works**

For example, a company wants its LLMClient ``support`` to answer at ``support.example.com``, and describes the domain
``example.com`` in a manifest:

1. ``smarter apply`` sends the manifest. :meth:`SAMCustomDomainBroker.apply` creates the
   :class:`~smarter.apps.core.customdomain.models.CustomDomain`. Nothing changes in DNS yet.
2. ``smarter deploy`` registers the domain. :meth:`SAMCustomDomainBroker.deploy` queues the
   :func:`~smarter.apps.core.customdomain.tasks.register_custom_domain.register_custom_domain` task, which creates the
   domain's DNS zone, an AWS Route53 hosted zone.
3. ``smarter describe`` returns the manifest with its ``status``, whose ``verificationMessage`` lists the NS records
   that the company must add to the DNS settings of the root domain.
4. Once the domain is delegated, its verification creates its certificate issuer, which issues a TLS certificate for
   each host on the domain. The company attaches the domain to the LLMClient with the REST API, ``POST
   /api/v1/llm-clients/<id>/customdomains/<id>``. A Proxy names the domain in its manifest's ``spec.customDomain``
   instead.

**Rules**

- The domain name of a registered CustomDomain cannot be changed.
- A CustomDomain cannot be deleted while an LLMClient or a Proxy uses it.
- Smarter never deletes a DNS zone, so ``undeploy`` is not implemented, and ``delete`` leaves the zone in place.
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
    """
    Raised when a command on a CustomDomain manifest fails for a reason that is specific to the kind.

    :class:`SAMCustomDomainBroker` raises it, for example, if a manifest changes the domain name of a registered
    domain, or if the database rejects a change. It carries the command and the kind, from which the CLI's API builds
    an error response.

    The more general failures, such as a resource that does not exist, have exceptions of their own in
    :mod:`smarter.lib.manifest.broker`.
    """

    @property
    def get_formatted_err_message(self):
        """
        Return the heading of this error's message.

        :returns: ``Smarter API CustomDomain Manifest Broker Error``.
        """
        return "Smarter API CustomDomain Manifest Broker Error"


class SAMCustomDomainBroker(AbstractBroker[CustomDomain, CustomDomain]):
    """
    Carries out the ``smarter`` CLI's commands on custom domains, such as registering ``example.com``.

    A broker stands between the manifest that a person writes and the rows and cloud resources that Smarter keeps.
    Every kind of Smarter resource has one, so that the same few commands work on all of them. For a custom domain,
    the difference between the commands matters: ``apply`` only records which domain the organization wants to use,
    whereas ``deploy`` creates a DNS zone, which is a billable cloud resource.

    The CLI's API creates a broker for each request. The broker converts between the manifest, a
    :class:`~smarter.apps.core.customdomain.manifest.models.custom_domain.model.SAMCustomDomain`, and the
    :class:`~smarter.apps.core.customdomain.models.CustomDomain` row, with :meth:`manifest_to_django_orm` and
    :meth:`django_orm_to_manifest_dict`.

    **Commands**

    - :meth:`apply` creates or updates the user's own CustomDomain.
    - :meth:`deploy` registers the domain with AWS Route53, in a Celery task.
    - :meth:`get` lists the CustomDomains that the user may read, and :meth:`describe` returns the manifest of one.
    - :meth:`delete` deletes the user's own CustomDomain, unless another resource uses it.
    - :meth:`example_manifest` returns an example.
    - :meth:`logs` returns empty logs, because a CustomDomain has none.
    - :meth:`prompt` and :meth:`undeploy` are not implemented.
    """

    _manifest: Optional[SAMCustomDomain] = None
    _pydantic_model: Type[SAMCustomDomain] = SAMCustomDomain
    deployable = True
    _custom_domain: Optional[CustomDomain] = None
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
        """
        Return the serializer of the items that :meth:`get` returns.

        :returns: :class:`~smarter.apps.core.customdomain.serializers.CustomDomainListSerializer`.
        """
        return CustomDomainListSerializer

    @property
    def ready(self) -> bool:
        """
        Whether the broker can process a command: it has a valid request, and either a manifest or an account.

        The first time that the broker is ready, this sends the app's ``broker_ready`` signal.

        :returns: True if the broker is ready.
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
    def custom_domain(self) -> Optional[CustomDomain]:
        """
        Return the user's own CustomDomain that has the broker's name.

        The property never creates a CustomDomain, which :meth:`apply` does. It does not find one that is only shared
        with the user.

        :returns: The CustomDomain, or None if it does not exist, or the broker has no user profile or name.
        """
        if self._custom_domain:
            return self._custom_domain
        if not self.user_profile or not self.name:
            return None
        self._custom_domain = CustomDomain.objects.filter(user_profile=self.user_profile, name=self.name).first()
        return self._custom_domain

    def manifest_to_django_orm(self) -> SmarterDictType:
        """
        Convert the manifest into the field values of a CustomDomain row.

        :returns: The values, keyed by field name, including the owner and the domain name.
        :raises SAMBrokerNotReadyError: If the manifest is not loaded.
        """
        if not self.manifest:
            raise SAMBrokerNotReadyError(f"Manifest not loaded for {self.kind} broker.", thing=self.kind)
        retval = {**super().manifest_to_django_orm()}
        retval["domain_name"] = self.manifest.spec.config.domainName
        return retval

    def django_orm_to_manifest_dict(self) -> Optional[SmarterDictType]:
        """
        Convert the CustomDomain into a manifest, including its status and DNS records.

        :returns: The manifest, as a dict, or None if the CustomDomain does not exist.
        :raises SAMBrokerNotReadyError: If the broker has no account or user profile.
        """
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
        """
        Return the class name and the id of this instance, formatted for a log message.

        :returns: The formatted name.
        """
        return self.formatted_text(f"{SAMCustomDomainBroker.__name__}[{id(self)}]")

    @property
    def kind(self) -> str:
        """
        Return the kind of manifest that the broker processes.

        :returns: ``CustomDomain``.
        """
        return MANIFEST_KIND

    @property
    def manifest(self) -> Optional[SAMCustomDomain]:
        """
        Return the manifest that the client sent, validated.

        :returns: The manifest, or None if the request contains none.
        :raises SAMCustomDomainBrokerError: If the cached manifest is not a ``SAMCustomDomain``.
        :raises pydantic.ValidationError: If the manifest is invalid.
        """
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
        """
        Invalidate the cached CustomDomain, and the user's cached list of CustomDomains.

        The base class then sends the ``cache_invalidate`` signal, for the caches of other apps.
        """
        if self.custom_domain:
            CustomDomain.get_cached_object(pk=self.custom_domain.pk, invalidate=True)
        if self.user_profile:
            CustomDomain.get_cached_objects(user_profile=self.user_profile, invalidate=True)
        return super().cache_invalidations()

    ORMMetaModelClass = CustomDomain
    """
    The Django model in which the broker looks up a custom domain by its name and owner.

    It is the same model as :attr:`ORMModelClass`, because a custom domain is stored in a single table.
    """

    @property
    def ORMModelClass(self) -> Type[CustomDomain]:
        """
        Return the Django model that stores the manifest's ``spec``.

        :returns: :class:`~smarter.apps.core.customdomain.models.CustomDomain`.
        """
        return CustomDomain

    def example_manifest(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return an example of a CustomDomain manifest, with the status of a domain that is being verified.

        :param request: The HTTP request.
        :param args: Positional arguments (unused).
        :param kwargs: Keyword arguments (unused).
        :returns: The response, whose data is the manifest.
        """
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
        """
        Return the CustomDomains that the user may read, sorted by name.

        At most :data:`MAX_RESULTS` are returned.

        :param request: The HTTP request.
        :param args: Positional arguments (unused).
        :param kwargs: The query parameters: an optional ``name``, which selects one CustomDomain, and an optional
            annotation selector.
        :returns: The response, whose data contains the CustomDomains, and the titles of their columns.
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
        Create or update the user's CustomDomain from the manifest.

        Applying does not register the domain: see :meth:`deploy`. Once a domain is registered, i.e. has an AWS
        Route53 hosted zone, its domain name cannot be changed.

        .. note::

            The tags are saved separately, because a ``TaggableManager`` can be set only on a saved row.

        :param request: The HTTP request.
        :param args: Positional arguments (unused).
        :param kwargs: Keyword arguments (unused).
        :returns: The response, whose data identifies the CustomDomain.
        :raises SAMBrokerNotReadyError: If the broker has no manifest.
        :raises SAMCustomDomainBrokerError: If the manifest changes the domain name of a registered domain, or the
            CustomDomain cannot be saved.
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
        Refuse the command: a CustomDomain cannot be prompted.

        :param request: The HTTP request.
        :param args: Positional arguments (unused).
        :param kwargs: Keyword arguments (unused).
        :raises SAMBrokerNotImplementedError: Always.
        """
        command = SmarterJournalCliCommands(self.prompt.__name__)
        raise SAMBrokerNotImplementedError(message="Prompt not implemented", thing=self.kind, command=command)

    def describe(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return the manifest of a CustomDomain, with its status.

        The user's own CustomDomain takes precedence over one of the same name that is shared with the user.

        :param request: The HTTP request.
        :param args: Positional arguments (unused).
        :param kwargs: Keyword arguments (unused).
        :returns: The response, whose data is the manifest.
        :raises SAMBrokerNotReadyError: If the broker has no name.
        :raises SAMBrokerNotFoundError: If the user may read no CustomDomain of the name.
        :raises SAMCustomDomainBrokerError: If the CustomDomain cannot be converted into a manifest.
        """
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
        """
        Return the LLMClient and the Proxies that use a CustomDomain.

        They prevent its deletion. ``LLMClient.custom_domain`` cascades, so deleting the domain would delete the
        LLMClient too, and a Proxy would lose its custom host.

        :param instance: The CustomDomain.
        :returns: The kinds, LLMClient and Proxy, each with the rows that use the domain.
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
        """
        Return the resources that a CustomDomain uses, of which there are none.

        :param instance: The CustomDomain.
        :returns: An empty list.
        """
        return []

    @memoized_dependencies
    def dependencies(self) -> List[SAMDependency]:
        """
        Return a broker for the LLMClient and for each Proxy that use this CustomDomain.

        The CustomDomain cannot be deleted while there are any: see :meth:`dependents`.

        :returns: The brokers, or an empty list if nothing uses the CustomDomain.
        """
        return self.dependency_brokers_for(self.custom_domain)

    def delete(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Delete the user's CustomDomain.

        Its ClusterIssuer is deleted afterwards, by a Celery task. Its AWS Route53 hosted zone is not deleted.

        :param request: The HTTP request.
        :param args: Positional arguments (unused).
        :param kwargs: Keyword arguments (unused).
        :returns: The response, whose data is empty.
        :raises SAMBrokerNotFoundError: If the user owns no CustomDomain of the name.
        :raises SAMBrokerDependenciesError: If an LLMClient or a Proxy uses the CustomDomain.
        :raises SAMCustomDomainBrokerError: If the CustomDomain cannot be deleted.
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
        Register the CustomDomain with AWS, by queueing the ``register_custom_domain`` Celery task.

        The task creates the domain's Route53 hosted zone, and starts its verification. The domain is verified once
        the zone's NS records, which ``status.verificationMessage`` lists, are added to the DNS settings of the root
        domain.

        :param request: The HTTP request.
        :param args: Positional arguments (unused).
        :param kwargs: Keyword arguments (unused).
        :returns: The response, with a message that the registration has started.
        :raises SAMBrokerNotFoundError: If the user owns no CustomDomain of the name.
        :raises SAMBrokerNotReadyError: If the broker has no account.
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
        Refuse the command: Smarter does not delete a CustomDomain's hosted zone.

        :param request: The HTTP request.
        :param args: Positional arguments (unused).
        :param kwargs: Keyword arguments (unused).
        :raises SAMBrokerNotImplementedError: Always.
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
