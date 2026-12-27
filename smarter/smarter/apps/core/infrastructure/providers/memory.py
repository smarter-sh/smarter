"""
A simulated cloud, for running the platform's code without a cloud account.

The tests must verify what Smarter does with DNS, certificates and storage. A real cloud would make them slow, cost
money and, with the real credentials in Smarter's containers, risk the production infrastructure. This provider behaves
like a cloud but keeps everything in the memory of the process, where a test can prepare and inspect it. A developer can
also run the platform with it, by setting ``SMARTER_PLATFORM_CLOUD_PROVIDER=memory``.

**What it provides**

- :class:`InMemoryProvider`: the cloud account, including the description of a Kubernetes cluster.
- :class:`InMemoryDNSService`, :class:`InMemoryCertificateService`, :class:`InMemoryStorageService` and
  :class:`InMemoryRemoteStorageService`: its services. They implement only the primitives, so the tests exercise the
  same operations, signals and errors as production.

**How it works**

.. code-block:: python

    from smarter.apps.core.infrastructure.providers import configure_provider
    from smarter.apps.core.infrastructure.providers.memory import InMemoryProvider
    from smarter.apps.core.infrastructure.services import infrastructure

    # 1. Install the provider, and prepare what the cloud contains.
    provider = InMemoryProvider()
    configure_provider(lambda: provider)
    provider.dns.add_zone("example.com", a_record=["192.0.2.10"])

    # 2. Run the code under test, which does not know that the cloud is simulated.
    infrastructure.storage.put_object("data-exports/42/export.zip", b"...", "application/zip")

    # 3. Inspect the result, and remove the provider.
    provider.storage.objects["data-exports/42/export.zip"].content
    configure_provider(None)

**Limits**

- Everything is lost when the process ends, and other processes, such as a Celery worker, do not see it.
- The URLs that the storage services return look real, but nothing answers at their addresses.
- The provider does not simulate Kubernetes, email, Slack or logs, which do not depend on a cloud. Each has an in-memory
  service in its own module of :mod:`smarter.apps.core.infrastructure.services`.
"""

import copy
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from urllib.parse import quote

from smarter.apps.core.infrastructure.cluster_health import ClusterHealth
from smarter.apps.core.infrastructure.const import CertificateStatus, CloudProviders
from smarter.apps.core.infrastructure.services.base import DiscoveredResource
from smarter.apps.core.infrastructure.services.certificates import (
    Certificate,
    CertificateService,
)
from smarter.apps.core.infrastructure.services.dns import (
    DNSRecord,
    DNSService,
    DNSZone,
    normalize_name,
)
from smarter.apps.core.infrastructure.services.remote_storage import (
    RemoteBucket,
    RemoteCdn,
    RemoteFile,
    RemoteStorageService,
)
from smarter.apps.core.infrastructure.services.storage import (
    StorageObject,
    StorageService,
)
from smarter.lib.typing import SmarterDictType

from .base import CloudProvider

ACCOUNT_ID = "000000000000"


class InMemoryDNSService(DNSService):
    """
    The DNS of the simulated cloud: zones and records that exist only in this process, and that nobody can resolve.

    :class:`InMemoryProvider` creates it. A test prepares a zone with :meth:`add_zone`, and then inspects ``zones``,
    which contains the zones by id, or ``records``, which contains the records of each zone, by the zone's id.

    As in Route53, a new zone has four name servers and an NS record. A record exists as soon as it is written, so
    nothing waits. Copies are returned, and changing one does not change the zone.

    :param provider: The simulated cloud to which the service belongs.
    """

    record_wait_seconds = 0

    def __init__(self, provider: "InMemoryProvider", **kwargs):
        super().__init__(provider_name=provider.provider_name, **kwargs)
        self.provider = provider
        self.zones: dict[str, DNSZone] = {}
        self.records: dict[str, list[DNSRecord]] = {}

    @property
    def ready(self) -> bool:
        """Whether the simulated cloud is ready."""
        return self.provider.ready

    def add_zone(self, domain: str, a_record: Optional[list[str]] = None) -> DNSZone:
        """
        Add a zone to prepare a test, optionally with an address record.

        No signal is sent, unlike with :meth:`get_or_create_zone`, because the zone is meant to have existed before.

        :param domain: The domain of the zone, e.g. ``api.example.com``.
        :param a_record: The IP addresses of the zone's A record, or None for no A record.
        :returns: The new zone.
        """
        zone = self._create_zone(domain)
        if a_record:
            self._upsert_record(zone.id, DNSRecord(name=domain, type="A", ttl=600, values=a_record), create=True)
        return zone

    def _find_zone(self, domain: str) -> Optional[DNSZone]:
        """
        Return the zone of a domain.

        :param domain: The domain.
        :returns: A copy of the zone, or None if there is none.
        """
        domain = normalize_name(domain)
        return next((copy.deepcopy(z) for z in self.zones.values() if z.name == domain), None)

    def _find_zone_by_id(self, zone_id: str) -> Optional[DNSZone]:
        """
        Return the zone that has an id.

        :param zone_id: The id, e.g. ``Z000000000001``.
        :returns: A copy of the zone, or None if there is none.
        """
        zone = self.zones.get(zone_id)
        return copy.deepcopy(zone) if zone else None

    def _create_zone(self, domain: str) -> DNSZone:
        """
        Create a zone with four name servers and an NS record.

        :param domain: The domain.
        :returns: A copy of the zone.
        """
        zone_id = f"Z{len(self.zones) + 1:012d}"
        name_servers = [f"ns-{i}.memory-dns.example" for i in range(1, 5)]
        zone = DNSZone(id=zone_id, name=domain, name_servers=name_servers)
        self.zones[zone_id] = zone
        self.records[zone_id] = [DNSRecord(name=domain, type="NS", ttl=172800, values=name_servers)]
        return copy.deepcopy(zone)

    def _delete_zone(self, zone: DNSZone) -> None:
        """
        Delete a zone and its records.

        :param zone: The zone.
        """
        self.zones.pop(zone.id, None)
        self.records.pop(zone.id, None)

    def _list_records(self, zone_id: str) -> list[DNSRecord]:
        """
        Return the records of a zone.

        :param zone_id: The id of the zone.
        :returns: Copies of the records, or an empty list for an unknown zone.
        """
        return copy.deepcopy(self.records.get(zone_id, []))

    def _upsert_record(self, zone_id: str, record: DNSRecord, create: bool) -> None:
        """
        Write a record, and replace any that has the same name and type.

        :param zone_id: The id of the zone.
        :param record: The record.
        :param create: Ignored. A real provider can refuse to create a record that exists, but this service replaces it.
        """
        records = self.records.setdefault(zone_id, [])
        records[:] = [r for r in records if (r.name, r.type) != (record.name, record.type)]
        records.append(copy.deepcopy(record))

    def _delete_record(self, zone_id: str, record: DNSRecord) -> None:
        """
        Delete the record that has the name and the type of another.

        :param zone_id: The id of the zone.
        :param record: The record, of which only the name and the type are used.
        """
        records = self.records.get(zone_id, [])
        records[:] = [r for r in records if (r.name, r.type) != (record.name, record.type)]


class InMemoryCertificateService(CertificateService):
    """
    The certificate authority of the simulated cloud, whose certificates contain no keys and secure nothing.

    :class:`InMemoryProvider` creates it. A new certificate awaits validation, as in a real cloud: it is issued when the
    validation records exist in the provider's DNS. A test can therefore verify the entire process. A test that needs
    only the result sets :attr:`issue_all`.

    ``certificates`` contains the certificates by id, e.g. ``memory:certificate/1``.

    :param provider: The simulated cloud to which the service belongs.
    :param dns: The DNS service in which the validation records are looked up.
    """

    validation_wait_seconds = 0

    def __init__(self, provider: "InMemoryProvider", dns: DNSService, **kwargs):
        super().__init__(provider.provider_name, dns, **kwargs)
        self.provider = provider
        self.certificates: dict[str, Certificate] = {}
        self.issue_all = False
        """Issue every certificate, whether or not its validation records exist."""

    @property
    def ready(self) -> bool:
        """Whether the simulated cloud is ready."""
        return self.provider.ready

    def _find_certificate_id(self, domain_name: str) -> Optional[str]:
        """
        Return the id of a domain's certificate.

        :param domain_name: The domain.
        :returns: The id, or None if the domain has no certificate.
        """
        domain_name = normalize_name(domain_name)
        return next((c.id for c in self.certificates.values() if c.domain_name == domain_name), None)

    def _request_certificate(self, domain_name: str) -> str:
        """
        Create a certificate that awaits validation, with one validation record.

        :param domain_name: The domain.
        :returns: The id of the certificate.
        """
        domain_name = normalize_name(domain_name)
        certificate_id = f"memory:certificate/{len(self.certificates) + 1}"
        self.certificates[certificate_id] = Certificate(
            id=certificate_id,
            domain_name=domain_name,
            status=CertificateStatus.PENDING_VALIDATION,
            validation_records=[
                DNSRecord(name=f"_validation.{domain_name}", type="CNAME", values=[f"_{len(self.certificates)}.memory"])
            ],
        )
        return certificate_id

    def _validated(self, certificate: Certificate) -> bool:
        """
        Return whether all the validation records of a certificate exist in the zone of its domain.

        :param certificate: The certificate.
        :returns: True if they exist. Only their names and types are compared, not their values.
        """
        zone = self.dns.get_zone(certificate.domain_name)
        if zone is None:
            return False
        return all(
            self.dns.get_record(zone.id, record.name, record.type) is not None
            for record in certificate.validation_records
        )

    def _describe_certificate(self, certificate_id: str) -> Optional[Certificate]:
        """
        Return a certificate, and issue it first if its validation is complete.

        :param certificate_id: The id of the certificate.
        :returns: A copy of the certificate, or None if there is none.
        """
        certificate = self.certificates.get(certificate_id)
        if certificate is None:
            return None
        if certificate.status == CertificateStatus.PENDING_VALIDATION and (
            self.issue_all or self._validated(certificate)
        ):
            certificate.status = CertificateStatus.ISSUED
        return copy.deepcopy(certificate)

    def _delete_certificate(self, certificate_id: str) -> None:
        """
        Delete a certificate.

        Deleting one that does not exist is not an error.

        :param certificate_id: The id of the certificate.
        """
        self.certificates.pop(certificate_id, None)


@dataclass
class StoredObject:
    """
    A file in the simulated cloud's private storage, with its contents.

    ``InMemoryStorageService`` creates one each time that the platform saves an object, so that a test can verify what
    was saved. The production counterpart is an object in an S3 bucket.
    :class:`~smarter.apps.core.infrastructure.services.storage.StorageObject` is different: it describes an object in a
    listing, and has no contents.

    **Fields**

    - ``content``: the bytes that were saved.
    - ``content_type``: the MIME type, e.g. ``application/zip``.
    - ``last_modified``: the time at which the object was saved, in UTC.
    """

    content: bytes
    content_type: str
    last_modified: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


class InMemoryStorageService(StorageService):
    """
    The private file storage of the simulated cloud.

    :class:`InMemoryProvider` creates it. The platform saves files such as data exports and generated images in it, and
    a test inspects them in :attr:`objects`, by their keys. Set :attr:`fail` to an error message to test a storage that
    does not work.

    A presigned URL has the form ``https://storage.memory.example/memory-exports/<key>?expires_in=<seconds>``. It shows
    what the code requested, but downloads nothing.

    :param provider: The simulated cloud to which the service belongs.
    """

    def __init__(self, provider: "InMemoryProvider", **kwargs):
        super().__init__(provider_name=provider.provider_name, **kwargs)
        self.provider = provider
        self.objects: dict[str, StoredObject] = {}
        """The objects, by key."""

        self.fail: Optional[str] = None
        """Set to make every operation fail with this error."""

    @property
    def ready(self) -> bool:
        """Whether the simulated cloud is ready."""
        return self.provider.ready

    @property
    def bucket(self) -> str:
        """The name of the only bucket, ``memory-exports``."""
        return "memory-exports"

    def _check(self) -> None:
        """
        Fail if a test has set :attr:`fail`.

        :raises RuntimeError: With the text of :attr:`fail`.
        """
        if self.fail:
            raise RuntimeError(self.fail)

    def _put_object(self, key: str, content: bytes, content_type: str) -> None:
        """
        Save an object, and replace any that has the same key.

        :param key: The key.
        :param content: The contents.
        :param content_type: The MIME type.
        :raises RuntimeError: If :attr:`fail` is set.
        """
        self._check()
        self.objects[key] = StoredObject(content=content, content_type=content_type)

    def _presigned_url(self, key: str, expires_in: int, filename: Optional[str]) -> str:
        """
        Return a URL that names the object, its lifetime and the file name, but downloads nothing.

        :param key: The key. The object does not have to exist, as with a real cloud.
        :param expires_in: The lifetime, in seconds.
        :param filename: The name under which the file would be saved, or None.
        :returns: The URL.
        :raises RuntimeError: If :attr:`fail` is set.
        """
        self._check()
        url = f"https://storage.memory.example/{self.bucket}/{quote(key)}?expires_in={expires_in}"
        if filename:
            url += f"&filename={quote(filename)}"
        return url

    def _get_object(self, key: str) -> bytes:
        """
        Return the contents of an object.

        :param key: The key.
        :returns: The contents.
        :raises KeyError: If the object does not exist.
        :raises RuntimeError: If :attr:`fail` is set.
        """
        self._check()
        stored = self.objects.get(key)
        if stored is None:
            raise KeyError(f"no object {key}")
        return stored.content

    def _delete_object(self, key: str) -> None:
        """
        Delete an object.

        Deleting one that does not exist is not an error.

        :param key: The key.
        :raises RuntimeError: If :attr:`fail` is set.
        """
        self._check()
        self.objects.pop(key, None)

    def _put_file(self, key: str, path: Path, content_type: str) -> None:
        """
        Save a file as an object.

        The whole file is read into memory.

        :param key: The key.
        :param path: The path of the file.
        :param content_type: The MIME type.
        :raises RuntimeError: If :attr:`fail` is set.
        """
        self._put_object(key, path.read_bytes(), content_type)

    def _list_objects(self, prefix: str) -> Iterator[StorageObject]:
        """
        Yield the objects whose keys begin with a prefix.

        :param prefix: The prefix.
        :returns: The objects, ordered by key.
        :raises RuntimeError: If :attr:`fail` is set.
        """
        self._check()
        for key in sorted(self.objects):
            if key.startswith(prefix):
                stored = self.objects[key]
                yield StorageObject(key=key, size=len(stored.content), last_modified=stored.last_modified)

    def _copy_object(self, key: str, new_key: str) -> None:
        """
        Copy an object to another key.

        :param key: The key of the object.
        :param new_key: The key of the copy.
        :raises KeyError: If the object does not exist.
        :raises RuntimeError: If :attr:`fail` is set.
        """
        self._check()
        self.objects[new_key] = self.objects[key]


class InMemoryRemoteStorageService(RemoteStorageService):
    """
    The buckets that other organizations keep in the simulated cloud, and permit the platform to read.

    :class:`InMemoryProvider` creates it. A test adds an organization's files with :meth:`add_file`, and runs the code
    of the FileLibraryPlugin that searches them.

    Access is verified as in a real cloud. A bucket can be read only with the same region, role and external id with
    which its files were added, because all of them are part of the key in :attr:`buckets`. Any other combination fails
    with ``AccessDenied``. A bucket without a role is the platform's own, and reading it assumes no role. The roles that
    were assumed are recorded in :attr:`assumed_roles`.

    Files have a name, a size and a time, but no contents. The URLs download nothing.

    :param provider: The simulated cloud to which the service belongs.
    """

    def __init__(self, provider: "InMemoryProvider", **kwargs):
        super().__init__(provider_name=provider.provider_name, **kwargs)
        self.provider = provider
        self.buckets: dict[RemoteBucket, dict[str, RemoteFile]] = {}
        """The files of each bucket, by key."""

        self.assumed_roles: list[tuple[Optional[str], Optional[str]]] = []
        """The role ARN and external id of each role that was assumed, in order."""

        self.fail: Optional[str] = None
        """Set to make every operation fail with this error."""

    @property
    def ready(self) -> bool:
        """Whether the simulated cloud is ready."""
        return self.provider.ready

    def add_file(
        self,
        bucket: RemoteBucket,
        key: str,
        size: int = 1024,
        last_modified: Optional[datetime] = None,
    ) -> RemoteFile:
        """
        Add a file to an organization's bucket, to prepare a test.

        :param bucket: The bucket, with the role and the external id that permit reading it.
        :param key: The key of the file, e.g. ``slides/week-1.pdf``.
        :param size: The size of the file, in bytes.
        :param last_modified: The time at which the file was written, or None for the start of 2026.
        :returns: The file.
        """
        if last_modified is None:
            last_modified = datetime(2026, 1, 1, tzinfo=timezone.utc)
        remote_file = RemoteFile(key=key, size=size, last_modified=last_modified)
        files = self.buckets.setdefault(bucket, {})
        files[key] = remote_file
        return remote_file

    def _assume_role(self, bucket: RemoteBucket) -> dict[str, RemoteFile]:
        """
        Verify that the platform may read a bucket, and record the role with which it does so.

        :param bucket: The bucket, with its role and external id.
        :returns: The files of the bucket, by key.
        :raises RuntimeError: If :attr:`fail` is set, or no file was added to exactly this bucket, role and external id.
        """
        if self.fail:
            raise RuntimeError(self.fail)
        if bucket.role_arn is not None:
            self.assumed_roles.append((bucket.role_arn, bucket.external_id))
        files = self.buckets.get(bucket)
        if files is None:
            raise RuntimeError(f"AccessDenied: {bucket.role_arn} may not be assumed with this external id.")
        return files

    def _list_files(self, bucket: RemoteBucket, prefix: str, limit: int) -> list[RemoteFile]:
        """
        Return the files of a bucket whose keys begin with a prefix.

        :param bucket: The bucket.
        :param prefix: The prefix, or empty for every file.
        :param limit: The maximum number of files.
        :returns: The files, ordered by key.
        :raises RuntimeError: If the bucket cannot be read, or :attr:`fail` is set.
        """
        files = self._assume_role(bucket)
        keys = sorted(files)
        listed = []
        for key in keys:
            if not key.startswith(prefix):
                continue
            listed.append(files[key])
            if len(listed) >= limit:
                break
        return listed

    def _download_url(
        self, bucket: RemoteBucket, key: str, expires_in: int, filename: Optional[str], inline: bool
    ) -> str:
        """
        Return a URL that names the file, its lifetime and how it would be opened, but downloads nothing.

        :param bucket: The bucket.
        :param key: The key of the file. The file does not have to exist.
        :param expires_in: The lifetime, in seconds.
        :param filename: The name under which the file would be saved, or None.
        :param inline: Whether the browser would show the file instead of saving it.
        :returns: The URL.
        :raises RuntimeError: If the bucket cannot be read, or :attr:`fail` is set.
        """
        self._assume_role(bucket)
        disposition = "inline" if inline else "attachment"
        url = f"https://remote-storage.memory.example/{bucket.name}/{quote(key)}"
        url += f"?expires_in={expires_in}&disposition={disposition}"
        if filename:
            url += f"&filename={quote(filename)}"
        return url

    def _cdn_url(self, cdn: RemoteCdn, key: str, expires_in: int) -> str:
        """
        Return a URL of the CDN that names the file and its lifetime, without a signature.

        :param cdn: The CDN. Its private key is not used.
        :param key: The key of the file.
        :param expires_in: The lifetime, in seconds.
        :returns: The URL.
        :raises RuntimeError: If :attr:`fail` is set.
        """
        if self.fail:
            raise RuntimeError(self.fail)
        url = f"https://{cdn.domain}/{quote(key)}?expires_in={expires_in}&key_pair_id={cdn.key_pair_id}"
        return url


class InMemoryProvider(CloudProvider):
    """
    An account with the simulated cloud, which costs nothing and disappears when the process ends.

    A test installs one with :func:`~smarter.apps.core.infrastructure.providers.configure_provider`, and then uses its
    services both to prepare the cloud and to inspect what the platform did with it. The module's documentation contains
    an example. The provider may be used in every unit test, because it reaches nothing real.

    **What a test can set**

    - ``ready``: False simulates an account whose credentials are rejected.
    - ``cluster_info``, :attr:`cluster_health` and :attr:`cluster_resources`: what the cloud reports about the
      Kubernetes cluster. By default, the cluster is active and healthy, and has no resources.

    ``kubeconfig_updates`` counts how often a kubeconfig was requested. The id of the account is always
    ``000000000000``.

    :param ready: Whether the provider is authenticated at first.
    """

    name = CloudProviders.MEMORY

    def __init__(self, ready: bool = True, **kwargs):
        super().__init__(allow_in_tests=True, **kwargs)
        self._ready = ready
        self._dns = InMemoryDNSService(self)
        self._certificates = InMemoryCertificateService(self, self._dns)
        self._storage = InMemoryStorageService(self)
        self._remote_storage = InMemoryRemoteStorageService(self)
        self.kubeconfig_updates = 0
        self.cluster_info: SmarterDictType = {
            "health": {"issues": []},
            "platformVersion": "memory",
            "status": "ACTIVE",
            "version": "1.33",
        }
        self.cluster_health: Optional[ClusterHealth] = None
        """The cluster's health, or None for the one that :attr:`cluster_info` describes."""
        self.cluster_resources: dict[str, list[DiscoveredResource]] = {}
        """The cloud resources of the cluster, by resource type, for the inventory."""

    @property
    def ready(self) -> bool:
        """
        Whether the provider is authenticated, which a test can set.

        Reading the value records it with :meth:`authentication_state`, which sends a signal when it changes.
        """
        return self.authentication_state(self.identity, error="the in-memory provider is not ready")

    @ready.setter
    def ready(self, value: bool) -> None:
        """
        Set whether the provider is authenticated, e.g. to test a platform without valid credentials.

        :param value: False to simulate credentials that the cloud rejects.
        """
        self._ready = value

    @property
    def identity(self) -> Optional[SmarterDictType]:
        """A fictitious identity, or None if the provider is not ready."""
        return {"Account": ACCOUNT_ID, "Arn": f"memory::{ACCOUNT_ID}:user/smarter"} if self._ready else None

    @property
    def account_id(self) -> Optional[str]:
        """The fictitious account id ``000000000000``, or None if the provider is not ready."""
        return ACCOUNT_ID if self._ready else None

    @property
    def sdk_version(self) -> str:
        """The text ``memory``, because the provider uses no SDK."""
        return "memory"

    @property
    def dns(self) -> InMemoryDNSService:
        """The DNS of the simulated cloud."""
        return self._dns

    @property
    def certificates(self) -> InMemoryCertificateService:
        """The certificate authority of the simulated cloud."""
        return self._certificates

    @property
    def storage(self) -> InMemoryStorageService:
        """The private file storage of the simulated cloud."""
        return self._storage

    @property
    def remote_storage(self) -> InMemoryRemoteStorageService:
        """The buckets of other organizations in the simulated cloud."""
        return self._remote_storage

    def update_kubeconfig(self) -> bool:
        """
        Count the request in ``kubeconfig_updates``, without writing a file.

        :returns: Whether the provider is ready.
        """
        self.kubeconfig_updates += 1
        return self._ready

    def get_kubernetes_cluster_info(self) -> SmarterDictType:
        """
        Return the description of the cluster that ``cluster_info`` contains.

        :returns: A shallow copy of the description.
        :raises InfrastructureNotReadyError: If the provider is not ready.
        """
        self.require_ready()
        return dict(self.cluster_info)

    def get_kubernetes_cluster_health(self) -> ClusterHealth:
        """
        Return the health of the cluster that a test has set in :attr:`cluster_health`.

        If it is None, the health is derived from ``cluster_info``, as in the base class.

        :returns: The health, as a copy that the caller can change without affecting the provider.
        :raises InfrastructureNotReadyError: If the provider is not ready.
        """
        if self.cluster_health is None:
            return super().get_kubernetes_cluster_health()
        self.require_ready()
        return self.cluster_health.model_copy(deep=True)

    def get_kubernetes_cluster_resources(self) -> dict[str, list[DiscoveredResource]]:
        """
        Return the cloud resources of the cluster that a test has set in :attr:`cluster_resources`.

        :returns: A copy of the resources, by type, or an empty dict if the provider is not ready.
        """
        if not self.ready:
            return {}
        return copy.deepcopy(self.cluster_resources)


__all__ = [
    "InMemoryCertificateService",
    "InMemoryDNSService",
    "InMemoryProvider",
    "InMemoryRemoteStorageService",
    "InMemoryStorageService",
    "StoredObject",
]
