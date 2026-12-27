"""
Test the AWS provider, :mod:`smarter.apps.core.infrastructure.providers.aws`, and its low-level helpers.

None of these tests reach AWS. The helpers use fake boto3 clients, :class:`FakeRoute53Client` and
:class:`FakeACMClient`, and a fixed identity. ``boto3.Session`` is patched, so that a helper without a fake client gets
a mock instead of the container's live AWS credentials.
"""

import base64
import os
import subprocess
import time
from typing import Any, Optional, TypeVar
from unittest.mock import MagicMock, PropertyMock, patch
from urllib.parse import parse_qs, urlparse

import boto3
import botocore.exceptions
from pydantic import SecretStr

from smarter.apps.core.infrastructure.const import CertificateStatus, CloudProviders
from smarter.apps.core.infrastructure.exceptions import (
    InfrastructureConfigurationError,
    InfrastructureNotReadyError,
    SmarterInfrastructureError,
)
from smarter.apps.core.infrastructure.providers.aws import AWSProvider
from smarter.apps.core.infrastructure.providers.aws.certificates import to_certificate
from smarter.apps.core.infrastructure.providers.aws.dns import to_record, to_record_set
from smarter.apps.core.infrastructure.providers.aws.helpers.acm import (
    AWSCertificateManager,
)
from smarter.apps.core.infrastructure.providers.aws.helpers.base import AWSBase
from smarter.apps.core.infrastructure.providers.aws.helpers.eks import (
    EKS_TOKEN_LIFETIME_SECONDS,
    AWSEks,
)
from smarter.apps.core.infrastructure.providers.aws.helpers.exceptions import (
    AWSNotReadyError,
    SmarterAWSError,
)
from smarter.apps.core.infrastructure.providers.aws.helpers.route53 import (
    AWSRoute53,
    hosted_zone_id,
)
from smarter.apps.core.infrastructure.services.base import DiscoveredResource
from smarter.apps.core.infrastructure.services.dns import DNSRecord
from smarter.apps.core.infrastructure.signals import (
    infrastructure_authenticated,
    infrastructure_authentication_failed,
    infrastructure_connected,
)
from smarter.lib import json
from smarter.lib.typing import SmarterDictType, required

from .base import InfrastructureTestBase

AWS = "smarter.apps.core.infrastructure.providers.aws"
HELPERS = f"{AWS}.helpers"
IDENTITY = {"UserId": "AIDATEST", "Account": "123456789012", "Arn": "arn:aws:iam::123456789012:user/test"}
HERE = os.path.abspath(os.path.dirname(__file__))
CERTIFICATE_DETAIL = os.path.join(HERE, "data", "acm_certificate_detail.json")
WEB_IDENTITY = {
    "AWS_ROLE_ARN": "arn:aws:iam::123456789012:role/smarter-test",
    "AWS_WEB_IDENTITY_TOKEN_FILE": "/var/run/secrets/eks.amazonaws.com/serviceaccount/token",
}
"""The environment that the EKS pod identity webhook gives a pod whose ServiceAccount has a role."""
BOTO3_SESSION = boto3.Session
"""The real boto3.Session class, which the tests patch, for the helpers' isinstance() check."""


class NotFoundError(Exception):
    """
    The error of the fake clients for a zone or certificate that does not exist.

    boto3 creates its exception classes at run time, as attributes of each client, e.g.
    ``client.exceptions.NoSuchHostedZone``. The fake clients provide this class there, as Route53's ``NoSuchHostedZone``
    and as ACM's ``ResourceNotFoundException``, so the helpers' ``except`` clauses work unchanged.
    """


class Paginator:
    """
    A fake boto3 paginator, which returns pages from a function.

    AWS returns long lists in pages, and boto3's paginators iterate over them. The fake clients create one of these for
    each list operation.

    :param pages: A function that receives the arguments of ``paginate()``, and returns the list of pages.
    """

    def __init__(self, pages):
        self.pages = pages

    def paginate(self, **kwargs):
        return self.pages(**kwargs)


class FakeRoute53Client:
    """
    An in-memory replacement for boto3's Route53 client, which stores hosted zones and their record sets.

    It returns responses in the format of the Route53 API, so that the tests also cover the helper's conversion of them:
    names end with a dot, zone ids begin with ``/hostedzone/``, and a new zone has a delegation set and its own NS and
    SOA records.

    **Attributes**

    - ``zones``: the response of ``get_hosted_zone()`` for each zone, by id, e.g. ``Z1``.
    - ``records``: the record sets of each zone, by the zone's id.
    - ``changes``: the action (``CREATE``, ``UPSERT`` or ``DELETE``) and the record set of each change, in order.
    """

    exceptions = MagicMock(NoSuchHostedZone=NotFoundError)

    def __init__(self):
        self.zones: dict[str, SmarterDictType] = {}
        self.records: dict[str, list[SmarterDictType]] = {}
        self.changes: list[tuple[str, SmarterDictType]] = []

    def create_hosted_zone(self, Name, CallerReference, HostedZoneConfig):  # pylint: disable=invalid-name
        zone_id = f"Z{len(self.zones) + 1}"
        zone = {"Id": f"/hostedzone/{zone_id}", "Name": f"{Name.rstrip('.')}."}
        name_servers = [f"ns-{zone_id}-{i}.awsdns.com" for i in (1, 2)]
        self.zones[zone_id] = {"HostedZone": zone, "DelegationSet": {"NameServers": name_servers}}
        self.records[zone_id] = [
            {
                "Name": zone["Name"],
                "Type": "NS",
                "TTL": 172800,
                "ResourceRecords": [{"Value": f"{n}."} for n in name_servers],
            },
            {"Name": zone["Name"], "Type": "SOA", "TTL": 900, "ResourceRecords": [{"Value": "soa"}]},
        ]
        return self.zones[zone_id]

    def get_hosted_zone(self, Id):  # pylint: disable=invalid-name
        if Id not in self.zones:
            raise NotFoundError(Id)
        return self.zones[Id]

    def delete_hosted_zone(self, Id):  # pylint: disable=invalid-name
        self.zones.pop(Id)
        self.records.pop(Id)

    def get_paginator(self, name):
        if name == "list_hosted_zones":
            return Paginator(lambda: [{"HostedZones": [z["HostedZone"] for z in self.zones.values()]}])
        return Paginator(lambda HostedZoneId: [{"ResourceRecordSets": list(self.records[HostedZoneId])}])

    def change_resource_record_sets(self, HostedZoneId, ChangeBatch):  # pylint: disable=invalid-name
        for change in ChangeBatch["Changes"]:
            record_set = change["ResourceRecordSet"]
            self.changes.append((change["Action"], record_set))
            records = self.records[HostedZoneId]
            key = (record_set["Name"].rstrip("."), record_set["Type"])
            records[:] = [r for r in records if (r["Name"].rstrip("."), r["Type"]) != key]
            if change["Action"] in ("CREATE", "UPSERT"):
                records.append({**record_set, "Name": f"{record_set['Name'].rstrip('.')}."})


class FakeACMClient:
    """
    An in-memory replacement for boto3's client of AWS Certificate Manager (ACM), which stores certificates.

    Each requested certificate is a copy of the recorded response in ``data/acm_certificate_detail.json``, with its own
    ARN and domain, and the status ``PENDING_VALIDATION``. A test issues it by changing its ``Status`` in
    ``certificates``.

    **Attributes**

    - ``template``: the recorded certificate.
    - ``certificates``: the certificates, by ARN.
    - ``requests``: the arguments of each ``request_certificate()`` call.
    """

    exceptions = MagicMock(ResourceNotFoundException=NotFoundError)

    def __init__(self):
        with open(CERTIFICATE_DETAIL, encoding="utf-8") as detail:
            self.template = json.loads(detail.read())["Certificate"]
        self.certificates: dict[str, SmarterDictType] = {}
        self.requests: list[SmarterDictType] = []
        """The keyword arguments of each request_certificate() call."""

    def get_paginator(self, name):
        return Paginator(
            lambda: [
                {
                    "CertificateSummaryList": [
                        {"DomainName": c["DomainName"], "CertificateArn": arn} for arn, c in self.certificates.items()
                    ]
                }
            ]
        )

    def request_certificate(self, DomainName, ValidationMethod, **kwargs):  # pylint: disable=invalid-name
        self.requests.append({"DomainName": DomainName, "ValidationMethod": ValidationMethod, **kwargs})
        arn = f"arn:aws:acm:us-east-1:123456789012:certificate/{len(self.certificates) + 1}"
        certificate = {
            **self.template,
            "CertificateArn": arn,
            "DomainName": DomainName,
            "SubjectAlternativeNames": kwargs.get("SubjectAlternativeNames", [DomainName]),
            "Status": "PENDING_VALIDATION",
        }
        self.certificates[arn] = certificate
        return {"CertificateArn": arn}

    def describe_certificate(self, CertificateArn):  # pylint: disable=invalid-name
        if CertificateArn not in self.certificates:
            raise NotFoundError(CertificateArn)
        return {"Certificate": self.certificates[CertificateArn]}

    def delete_certificate(self, CertificateArn):  # pylint: disable=invalid-name
        if CertificateArn not in self.certificates:
            raise NotFoundError(CertificateArn)
        del self.certificates[CertificateArn]


AWSHelperType = TypeVar("AWSHelperType", bound=AWSBase)


def connect(helper: AWSHelperType, client: Any) -> AWSHelperType:
    """
    Give a helper a fake client and identity, so that it is ready without a request to AWS.

    :param helper: The helper, e.g. an ``AWSRoute53``.
    :param client: The fake boto3 client.
    :returns: The same helper.
    """
    helper._client = client  # pylint: disable=protected-access
    helper._identity = dict(IDENTITY)  # pylint: disable=protected-access
    return helper


class AWSTestBase(InfrastructureTestBase):
    """
    The base class of the tests of the AWS provider, which prevents them from reaching AWS.

    **What setUp() sets**

    - :attr:`session`: the mock that replaces the ``boto3.Session`` class in the helpers.
    - ``route53_client``: a new :class:`FakeRoute53Client`.
    - ``acm_client``: a new :class:`FakeACMClient`.

    The platform's provider remains the in-memory one. A test that needs the AWS provider calls :meth:`aws_provider`,
    and can assign the result to ``self.provider`` to install it.
    """

    session: MagicMock

    def setUp(self):
        super().setUp()
        patcher = patch(f"{HELPERS}.base.boto3.Session")
        self.session = patcher.start()
        self.addCleanup(patcher.stop)
        self.route53_client = FakeRoute53Client()
        self.acm_client = FakeACMClient()

    def aws_provider(self) -> AWSProvider:
        """
        Return an AWS provider that is allowed in the tests, and whose helpers have the fake clients.

        Its DNS and certificate services don't wait between their attempts.

        :returns: The provider. Its EKS helper is not connected: a test that needs one sets ``_eks``.
        """
        provider = AWSProvider(allow_in_tests=True)
        provider._base = connect(AWSBase(), MagicMock())  # pylint: disable=protected-access
        # aws_session returns None without credentials, as in CI, so give it the patched session.
        provider._base._aws_session = self.session.return_value  # pylint: disable=protected-access
        route53 = connect(AWSRoute53(), self.route53_client)
        acm = connect(AWSCertificateManager(), self.acm_client)
        provider.dns._route53 = route53  # pylint: disable=protected-access
        provider.certificates._acm = acm  # pylint: disable=protected-access
        provider.dns.record_wait_seconds = 0
        provider.certificates.validation_wait_seconds = 0
        return provider


class TestAWSProvider(AWSTestBase):
    """
    Test the AWS provider: its authentication, its refusal to run in unit tests, and its cluster operations.

    The provider is ready only if AWS accepts the platform's credentials, and it sends a signal when that is determined.
    It describes the EKS cluster, and lists the cluster, its add-ons and its node groups for the inventory, which gets
    an empty result instead of an exception if AWS refuses. The EKS helper has a mock client.
    """

    def test_refused_in_unit_tests(self):
        """The AWS provider refuses to reach AWS in the unit tests, unless it is explicitly allowed to."""
        provider = AWSProvider()
        self.assertEqual(provider.name, CloudProviders.AWS)
        self.assertFalse(provider.ready)
        self.assertIsNone(provider.identity)
        self.assertIsNone(provider.account_id)
        self.assertFalse(provider.update_kubeconfig())
        with self.assertRaises(InfrastructureConfigurationError):
            provider.base  # pylint: disable=pointless-statement
        with self.assertRaises(InfrastructureConfigurationError):
            provider.eks  # pylint: disable=pointless-statement
        with self.assertRaises(InfrastructureConfigurationError):
            provider.dns.route53  # pylint: disable=pointless-statement
        with self.assertRaises(InfrastructureConfigurationError):
            provider.certificates.acm  # pylint: disable=pointless-statement
        self.assertFalse(provider.dns.ready)
        self.assertEqual(provider.sdk_version, boto3.__version__)

    def test_authenticated(self):
        events = self.capture(infrastructure_authenticated)
        provider = self.aws_provider()
        self.assertTrue(provider.ready)
        self.assertEqual(provider.account_id, "123456789012")
        self.assertEqual(self.sent(events, infrastructure_authenticated)[0]["identity"], IDENTITY)
        self.assertIsNotNone(provider.session)

    def test_not_authenticated(self):
        events = self.capture(infrastructure_authentication_failed)
        provider = AWSProvider(allow_in_tests=True)
        with patch.object(AWSBase, "identity", new_callable=PropertyMock, return_value=None):
            self.assertFalse(provider.ready)
        with patch.object(AWSBase, "identity", new_callable=PropertyMock, side_effect=RuntimeError("expired")):
            self.assertFalse(provider.ready)
        self.assertEqual(len(self.sent(events, infrastructure_authentication_failed)), 1)

    def test_kubernetes_cluster(self):
        provider = self.aws_provider()
        eks = connect(AWSEks(), MagicMock())
        eks.client.describe_cluster.return_value = {
            "cluster": {"health": {}, "platformVersion": "eks.1", "status": "ACTIVE", "version": "1.33", "other": 1}
        }
        provider._eks = eks  # pylint: disable=protected-access
        # set the cluster name here, so the test does not depend on the environment's .env.
        with patch(f"{HELPERS}.eks.smarter_settings") as settings:
            settings.subsystem_k8s_cluster_name = "cluster"
            self.assertEqual(
                provider.get_kubernetes_cluster_info(),
                {"health": {}, "platformVersion": "eks.1", "status": "ACTIVE", "version": "1.33"},
            )
        eks.client.describe_cluster.assert_called_once_with(name="cluster")
        with patch.object(AWSEks, "update_kubeconfig", return_value=True):
            self.assertTrue(provider.update_kubeconfig())

    def test_kubernetes_cluster_resources(self):
        provider = self.aws_provider()
        eks = connect(AWSEks(), MagicMock())
        provider._eks = eks  # pylint: disable=protected-access
        with patch.object(AWSEks, "get_cluster_resources") as get:
            get.return_value = {
                "cluster": [{"name": "cluster", "arn": "arn:cluster"}],
                "addons": [{"name": "coredns", "arn": "arn:addon"}, {"name": "", "arn": ""}],
                "nodegroups": [{"name": "default", "arn": "arn:nodegroup"}],
            }
            resources = provider.get_kubernetes_cluster_resources()
            self.assertEqual(
                resources["kubernetes.cluster"],
                [DiscoveredResource("kubernetes.cluster", "cluster", "arn:cluster", billable=True)],
            )
            self.assertEqual(
                resources["kubernetes.addon"], [DiscoveredResource("kubernetes.addon", "coredns", "arn:addon")]
            )
            self.assertFalse(resources["kubernetes.nodegroup"][0].billable)
            get.side_effect = AWSNotReadyError("k8s_cluster_name is not set.")
            self.assertEqual(provider.get_kubernetes_cluster_resources(), {})
            get.side_effect = RuntimeError("AccessDenied")
            self.assertEqual(provider.get_kubernetes_cluster_resources(), {})

    def test_kubernetes_cluster_resources_not_ready(self):
        self.assertEqual(AWSProvider().get_kubernetes_cluster_resources(), {})

    def test_kubernetes_cluster_not_ready(self):
        with self.assertRaises(InfrastructureNotReadyError):
            AWSProvider().get_kubernetes_cluster_info()

    def test_lazy_helpers(self):
        provider = AWSProvider(allow_in_tests=True)
        self.assertIsInstance(provider.base, AWSBase)
        self.assertIs(provider.base, provider.base)
        self.assertIsInstance(provider.eks, AWSEks)
        self.assertIs(provider.dns, provider.dns)
        self.assertIs(provider.certificates.dns, provider.dns)


class TestRoute53DNSService(AWSTestBase):
    """
    Test the DNS operations of the platform on AWS, down to the requests that Route53 would receive.

    The operations themselves are tested with the in-memory provider in
    :mod:`smarter.apps.core.infrastructure.tests.test_dns`. These tests cover what is specific to Route53: its id and
    name formats, the quotes around TXT values, alias records, and the action of each change. The provider is an AWS
    provider with a :class:`FakeRoute53Client`, whose ``changes`` the tests examine.
    """

    # setUp replaces the base's in-memory provider, which configure_provider() reads from self.provider.
    provider: AWSProvider  # type: ignore[assignment]

    def setUp(self):
        super().setUp()
        self.provider = self.aws_provider()
        self.dns = self.provider.dns

    def test_zones(self):
        zone, created = self.dns.get_or_create_zone("example.com")
        self.assertTrue(created)
        self.assertEqual((zone.id, zone.name), ("Z1", "example.com"))
        self.assertEqual(zone.name_servers, ["ns-z1-1.awsdns.com", "ns-z1-2.awsdns.com"])
        self.assertEqual(required(self.dns.get_zone("example.com"), "zone").id, "Z1")
        # ids with Route53's /hostedzone/ prefix, which older rows store, work too.
        self.assertEqual(required(self.dns.get_zone_by_id("/hostedzone/Z1"), "zone").name, "example.com")
        self.assertEqual(self.dns.get_name_servers("Z1"), zone.name_servers)
        self.assertIsNone(self.dns.get_zone_by_id("ZNOPE"))
        self.assertIsNone(self.dns.get_zone("other.com"))

    def test_records(self):
        zone, _ = self.dns.get_or_create_zone("example.com")
        record, created = self.dns.get_or_create_record(zone.id, "www.example.com", "A", ttl=300, values=["192.0.2.1"])
        self.assertTrue(created)
        self.assertEqual(self.route53_client.changes[-1][0], "CREATE")
        self.assertEqual(record, DNSRecord(name="www.example.com", type="A", ttl=300, values=["192.0.2.1"]))
        _, created = self.dns.get_or_create_record(zone.id, "www.example.com", "A", ttl=300, values=["192.0.2.2"])
        self.assertFalse(created)
        self.assertEqual(self.route53_client.changes[-1][0], "UPSERT")
        self.assertTrue(self.dns.delete_record(zone.id, "www.example.com", "A"))
        action, record_set = self.route53_client.changes[-1]
        self.assertEqual(action, "DELETE")
        self.assertEqual(record_set["ResourceRecords"], [{"Value": "192.0.2.2"}])

    def test_txt_and_validation_records(self):
        """TXT values are quoted for Route53 and unquoted for the platform, and CNAME values are never quoted."""
        zone, _ = self.dns.get_or_create_zone("example.com")
        record, _ = self.dns.get_or_create_record(zone.id, "_acme-challenge.example.com", "TXT", values=["token"])
        self.assertEqual(record.values, ["token"])
        self.assertEqual(self.route53_client.changes[-1][1]["ResourceRecords"], [{"Value": '"token"'}])
        self.dns.get_or_create_record(zone.id, "_x1.example.com", "CNAME", values=["_x2.acm-validations.aws."])
        self.assertEqual(self.route53_client.changes[-1][1]["ResourceRecords"], [{"Value": "_x2.acm-validations.aws."}])

    def test_create_domain_a_record_with_alias(self):
        """The environment's alias A record, e.g. of its load balancer, is copied as an alias, without a TTL."""
        zone, _ = self.dns.get_or_create_zone("api.example.com")
        alias = {"HostedZoneId": "ZLB", "DNSName": "lb.elb.amazonaws.com.", "EvaluateTargetHealth": True}
        self.dns.get_or_create_record(zone.id, "api.example.com", "A", alias=alias)
        record, created = self.dns.create_domain_a_record("app.api.example.com", "api.example.com")
        self.assertTrue(created)
        self.assertEqual(record.alias, alias)
        self.assertNotIn("TTL", self.route53_client.changes[-1][1])

    def test_delete_zone(self):
        """A zone's own records are deleted first, because Route53 refuses to delete a zone that still has them."""
        zone, _ = self.dns.get_or_create_zone("example.com")
        self.dns.get_or_create_record(zone.id, "www.example.com", "A", values=["192.0.2.1"])
        self.assertTrue(self.dns.delete_zone("example.com"))
        self.assertEqual(self.route53_client.zones, {})
        deleted = [record_set["Type"] for action, record_set in self.route53_client.changes if action == "DELETE"]
        self.assertEqual(deleted, ["A"])

    def test_connected_once(self):
        events = self.capture(infrastructure_connected)
        provider = AWSProvider(allow_in_tests=True)
        with patch(f"{AWS}.dns.AWSRoute53") as helper_class:
            self.assertIs(provider.dns.route53, helper_class.return_value)
            self.assertIs(provider.dns.route53, helper_class.return_value)
        helper_class.assert_called_once()
        self.assertEqual(len(self.sent(events, infrastructure_connected)), 1)

    def test_conversions(self):
        record = to_record({"Name": "a.example.com.", "Type": "txt", "TTL": 60, "ResourceRecords": [{"Value": '"x"'}]})
        self.assertEqual((record.name, record.type, record.values), ("a.example.com", "TXT", ["x"]))
        self.assertEqual(to_record_set(record)["ResourceRecords"], [{"Value": '"x"'}])
        self.assertEqual(hosted_zone_id("/hostedzone/Z9"), "Z9")


class TestACMCertificateService(AWSTestBase):
    """
    Test the certificate operations of the platform on AWS, down to the requests that ACM would receive.

    The tests take a certificate through its whole life: it is requested, its validation record is created in the
    domain's Route53 zone, it is issued, and it is deleted. The provider is an AWS provider with a
    :class:`FakeACMClient` and a :class:`FakeRoute53Client`. A test issues a certificate by changing its status in the
    fake client.
    """

    # setUp replaces the base's in-memory provider, which configure_provider() reads from self.provider.
    provider: AWSProvider  # type: ignore[assignment]

    def setUp(self):
        super().setUp()
        self.provider = self.aws_provider()
        self.certificates = self.provider.certificates

    def test_certificate_lifecycle(self):
        certificate_id, created = self.certificates.get_or_create_certificate("example.com")
        self.assertTrue(created)
        self.assertEqual(self.certificates.get_certificate_id("example.com"), certificate_id)
        self.assertEqual(self.certificates.certificate_status(certificate_id), "PENDING_VALIDATION")

        # the domain's one validation record, from ACM's DomainValidationOptions.
        records = self.certificates.create_validation_records(certificate_id)
        self.assertEqual([r.name for r in records], ["_x1.example.com"])
        zone = required(self.provider.dns.get_zone("example.com"), "zone")
        record = required(self.provider.dns.get_record(zone.id, "_x1.example.com", "CNAME"), "record")
        self.assertEqual(record.values, ["_x2.acm-validations.aws."])

        self.acm_client.certificates[certificate_id]["Status"] = "ISSUED"
        self.assertTrue(self.certificates.is_issued(certificate_id))
        self.assertTrue(self.certificates.delete_certificate(certificate_id))
        self.assertFalse(self.certificates.delete_certificate(certificate_id))

    def test_certificate_names_only_its_domain(self):
        """A certificate is requested for its domain alone, with no wildcard subject alternative name."""
        certificate_id, _ = self.certificates.get_or_create_certificate("example.com")
        self.assertEqual(self.acm_client.requests, [{"DomainName": "example.com", "ValidationMethod": "DNS"}])
        self.assertEqual(self.acm_client.certificates[certificate_id]["SubjectAlternativeNames"], ["example.com"])

    def test_to_certificate(self):
        with open(CERTIFICATE_DETAIL, encoding="utf-8") as detail:
            certificate = to_certificate(json.loads(detail.read())["Certificate"])
        self.assertEqual(certificate.domain_name, "example.com")
        self.assertEqual(len(certificate.validation_records), 1)
        self.assertFalse(certificate.is_issued)
        self.assertEqual(
            to_certificate(
                {"CertificateArn": "a", "DomainName": "d", "Status": CertificateStatus.ISSUED}
            ).validation_records,
            [],
        )

    def test_helper_delete_missing_certificate(self):
        """The helper treats a certificate that does not exist as deleted."""
        self.certificates.acm.delete_certificate("arn:missing")


class TestAWSHelpers(AWSTestBase):
    """
    Test the low-level AWS helpers for Route53, ACM and EKS, without the services that use them.

    A helper that is not ready raises ``AWSNotReadyError`` before any request. The other tests cover the EKS helper: how
    it configures kubectl, lists the cluster's resources and creates the token with which kubectl authenticates. The
    settings and the ``aws`` command are patched, and the EKS client is a mock. A token is signed locally with AWS's
    published example credentials, so no request is needed.
    """

    def test_not_ready(self):
        for helper, attribute in ((AWSRoute53(), "route53"), (AWSCertificateManager(), "acm")):
            with self.subTest(helper=type(helper).__name__):
                with patch.object(type(helper), "ready", new_callable=PropertyMock, return_value=False):
                    with self.assertRaises(AWSNotReadyError):
                        getattr(helper, attribute)
        with patch.object(AWSEks, "ready", new_callable=PropertyMock, return_value=False):
            with self.assertRaises(AWSNotReadyError):
                AWSEks().get_kubernetes_info()

    def test_update_kubeconfig(self):
        eks = AWSEks()
        with (
            patch(f"{HELPERS}.eks.smarter_settings") as settings,
            patch(f"{HELPERS}.eks.subprocess.check_call") as call,
        ):
            settings.subsystem_k8s_cluster_name = "cluster"
            settings.aws_region = "us-east-1"
            with self.assertLogs(f"{HELPERS}.eks", level="INFO") as logs:
                self.assertTrue(eks.update_kubeconfig())
            self.assertIn("kubectl is configured", logs.output[-1])
            self.assertIn("cluster in us-east-1", logs.output[-1])
            self.assertEqual(call.call_args.args[0][:3], ["aws", "eks", "update-kubeconfig"])
            # its stdout names the cluster's arn, which holds the AWS account id
            self.assertIs(call.call_args.kwargs["stdout"], subprocess.DEVNULL)
            call.side_effect = subprocess.CalledProcessError(1, "aws")
            self.assertFalse(eks.update_kubeconfig())
            settings.subsystem_k8s_cluster_name = None
            self.assertFalse(eks.update_kubeconfig())

    def test_missing_cluster_name_is_logged_once(self):
        """Without a cluster name, nothing reaches EKS, and how to set it is logged once per process."""
        eks = connect(AWSEks(), MagicMock())
        with (
            patch(f"{HELPERS}.eks.smarter_settings") as settings,
            patch(f"{HELPERS}.eks.subprocess.check_call") as call,
            patch(f"{HELPERS}.eks.logger") as logger,
            patch.object(AWSEks, "_cluster_name_warned", False),
        ):
            settings.subsystem_k8s_cluster_name = None
            self.assertFalse(eks.update_kubeconfig())
            self.assertFalse(eks.update_kubeconfig())
            with self.assertRaises(AWSNotReadyError):
                eks.get_kubernetes_info()
        call.assert_not_called()
        eks.client.describe_cluster.assert_not_called()
        logger.error.assert_called_once()
        self.assertIn("SMARTER_SUBSYSTEM_K8S_CLUSTER_NAME", logger.error.call_args.args[0])

    def test_get_kubernetes_info(self):
        eks = connect(AWSEks(), MagicMock())
        eks.client.describe_cluster.return_value = {"cluster": {"status": "ACTIVE", "version": "1.33"}}
        with patch(f"{HELPERS}.eks.smarter_settings") as settings:
            settings.subsystem_k8s_cluster_name = "cluster"
            info = eks.get_kubernetes_info()
        eks.client.describe_cluster.assert_called_once_with(name="cluster")
        self.assertEqual(info["status"], "ACTIVE")

    def test_get_cluster_resources(self):
        eks = connect(AWSEks(), MagicMock())
        eks.client.describe_cluster.return_value = {"cluster": {"name": "cluster", "arn": "arn:cluster"}}
        pages = {
            "list_addons": [{"addons": ["coredns", "vpc-cni"]}],
            "list_nodegroups": [{"nodegroups": ["default"]}, {"nodegroups": []}],
        }
        eks.client.get_paginator.side_effect = lambda name: Paginator(lambda clusterName: pages[name])
        eks.client.describe_addon.side_effect = lambda clusterName, addonName: {
            "addon": {"addonName": addonName, "addonArn": f"arn:addon/{addonName}"}
        }
        eks.client.describe_nodegroup.side_effect = lambda clusterName, nodegroupName: {
            "nodegroup": {"nodegroupName": nodegroupName, "nodegroupArn": f"arn:nodegroup/{nodegroupName}"}
        }
        with patch(f"{HELPERS}.eks.smarter_settings") as settings:
            settings.subsystem_k8s_cluster_name = "cluster"
            resources = eks.get_cluster_resources()
        self.assertEqual(resources["cluster"], [{"name": "cluster", "arn": "arn:cluster"}])
        self.assertEqual([a["name"] for a in resources["addons"]], ["coredns", "vpc-cni"])
        self.assertEqual(resources["nodegroups"], [{"name": "default", "arn": "arn:nodegroup/default"}])
        eks.client.describe_addon.assert_any_call(clusterName="cluster", addonName="vpc-cni")

    def test_get_cluster_resources_not_ready(self):
        with patch.object(AWSEks, "ready", new_callable=PropertyMock, return_value=False):
            with self.assertRaises(AWSNotReadyError):
                AWSEks().get_cluster_resources()
        eks = connect(AWSEks(), MagicMock())
        with patch(f"{HELPERS}.eks.smarter_settings") as settings, patch.object(AWSEks, "_cluster_name_warned", True):
            settings.subsystem_k8s_cluster_name = None
            with self.assertRaises(AWSNotReadyError):
                eks.get_cluster_resources()
        eks.client.describe_cluster.assert_not_called()

    def test_get_token(self):
        """The EKS token is a presigned STS GetCallerIdentity URL for the cluster, as ``aws eks get-token`` creates."""
        eks = connect(AWSEks(), MagicMock())
        # boto3.Session is patched; boto3.session.Session is not. Presigning makes no request.
        eks._aws_session = boto3.session.Session(  # pylint: disable=protected-access
            aws_access_key_id="AKIAIOSFODNN7EXAMPLE",
            aws_secret_access_key="wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY",  # nosec B106
            region_name="ca-central-1",
        )
        eks._aws_region = "ca-central-1"  # pylint: disable=protected-access
        with patch(f"{HELPERS}.eks.smarter_settings") as settings:
            settings.subsystem_k8s_cluster_name = "cluster"
            before = time.time()
            token, expires = eks.get_token()
        self.assertTrue(token.startswith("k8s-aws-v1."))
        encoded = token.removeprefix("k8s-aws-v1.")
        url = urlparse(base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)).decode("utf-8"))
        query = parse_qs(url.query)
        self.assertEqual(url.netloc, "sts.ca-central-1.amazonaws.com")
        self.assertEqual(query["Action"], ["GetCallerIdentity"])
        self.assertEqual(query["X-Amz-Expires"], ["60"])
        self.assertIn("x-k8s-aws-id", query["X-Amz-SignedHeaders"][0])
        self.assertTrue(query["X-Amz-Credential"][0].startswith("AKIAIOSFODNN7EXAMPLE/"))
        self.assertAlmostEqual(expires, before + EKS_TOKEN_LIFETIME_SECONDS, delta=5)

    def test_get_token_not_ready(self):
        eks = AWSEks()
        with patch(f"{HELPERS}.eks.smarter_settings") as settings:
            settings.subsystem_k8s_cluster_name = None
            with self.assertRaises(AWSNotReadyError):
                eks.get_token()

    def test_provider_kubernetes_token(self):
        """The provider returns the EKS token, or None if there is none, so that kubectl uses its kubeconfig."""
        self.assertIsNone(AWSProvider().get_kubernetes_token())
        provider = self.aws_provider()
        provider._eks = connect(AWSEks(), MagicMock())  # pylint: disable=protected-access
        with patch.object(AWSEks, "get_token", return_value=("token", 1.0)):
            self.assertEqual(provider.get_kubernetes_token(), ("token", 1.0))
        with patch.object(AWSEks, "get_token", side_effect=AWSNotReadyError("no cluster")):
            self.assertIsNone(provider.get_kubernetes_token())

    def test_exceptions(self):
        self.assertTrue(issubclass(AWSNotReadyError, InfrastructureNotReadyError))
        self.assertTrue(issubclass(SmarterAWSError, Exception))


class TestAWSBase(AWSTestBase):
    """
    Test how the AWS helpers choose their credentials, open a session and identify the account.

    The platform runs on a developer's computer with a profile or a key pair, and in AWS with the IAM role of its pod.
    :class:`~smarter.apps.core.infrastructure.providers.aws.helpers.base.AWSBase` selects the credentials from the
    settings and the environment, and names their source, so that an operator can see which ones are in use. Its
    identity is requested once from STS, and then cached. Each test creates its helper with :meth:`base`, from fake
    settings and a controlled environment.
    """

    def settings(self, **overrides) -> MagicMock:
        """
        Return fake settings without credentials, in the region ``us-east-1``.

        :param overrides: The settings to change, by name.
        :returns: The settings.
        """
        settings = MagicMock(
            aws_access_key_id=None,
            aws_secret_access_key=None,
            aws_region="us-east-1",
            aws_profile=None,
            debug_mode=False,
        )
        for key, value in overrides.items():
            setattr(settings, key, value)
        return settings

    def base(
        self,
        aws_deployed: bool = False,
        web_identity: bool = False,
        arguments: Optional[SmarterDictType] = None,
        **settings,
    ) -> AWSBase:
        """
        Return a helper that was created with these settings and this environment.

        :param aws_deployed: Whether ``AWS_DEPLOYED`` is set, as it is inside AWS.
        :param web_identity: Whether the pod has an IAM role for its ServiceAccount: see :data:`WEB_IDENTITY`.
        :param arguments: The arguments of the helper's constructor, by name.
        :param settings: The settings to change, by name.
        :returns: The helper. The settings and the environment are restored when this method returns.
        """
        environment = {}
        if aws_deployed:
            environment["AWS_DEPLOYED"] = "1"
        if web_identity:
            environment.update(WEB_IDENTITY)
        with (
            patch(f"{HELPERS}.base.smarter_settings", self.settings(**settings)),
            patch.dict(os.environ, environment),
        ):
            if not aws_deployed:
                os.environ.pop("AWS_DEPLOYED", None)
            if not web_identity:
                for name in WEB_IDENTITY:
                    os.environ.pop(name, None)
            return AWSBase(**(arguments or {}))

    def test_not_initialized(self):
        base = self.base()
        self.assertFalse(base.authentication_credentials_are_initialized)
        self.assertIsNone(base.aws_session)
        self.assertIsNone(base.identity)
        self.assertFalse(base.ready)
        self.assertIsNone(base.aws_account_id)
        self.assertIsNone(base.aws_iam_arn)
        self.assertIn("not", base.authentication_credentials_state.lower())

    def test_profile(self):
        base = self.base(aws_profile="smarter")
        self.assertEqual(base.aws_access_key_id_source, "aws_profile")
        self.assertIs(base.aws_session, self.session.return_value)
        self.session.assert_called_with(profile_name="smarter", region_name="us-east-1")

    def test_missing_profile_falls_back(self):
        self.session.side_effect = [botocore.exceptions.ProfileNotFound(profile="smarter"), MagicMock()]
        base = self.base(aws_profile="smarter")
        self.assertIsNotNone(base.aws_session)

    def test_key_pair(self):
        base = self.base(aws_access_key_id=SecretStr("from-settings"), aws_secret_access_key=SecretStr("secret"))
        self.assertEqual(base.aws_access_key_id_source, "smarter_settings")
        self.assertEqual(base.aws_secret_access_key_source, "smarter_settings")
        self.assertEqual(base.aws_access_key_id, "from-settings")
        self.assertIsNotNone(base.aws_session)
        self.assertEqual(base.aws_auth["aws_region"], "us-east-1")

    def test_passed_key_pair(self):
        """A key pair that is passed as arguments is used, whether or not the settings have one."""
        arguments = {"aws_access_key_id": "passed-id", "aws_secret_access_key": "passed-secret"}
        configured: SmarterDictType = {
            "aws_access_key_id": SecretStr("from-settings"),
            "aws_secret_access_key": SecretStr("secret"),
        }
        for settings in ({}, configured):
            with self.subTest(settings=list(settings)):
                base = self.base(arguments=arguments, **settings)
                self.assertTrue(base.authentication_credentials_are_initialized)
                self.assertEqual(base.aws_access_key_id, "passed-id")
                self.assertEqual(base.aws_secret_access_key, "passed-secret")
                self.assertEqual(base.aws_access_key_id_source, "passed parameter")
                self.assertEqual(base.aws_secret_access_key_source, "passed parameter")

    def test_key_pair_error(self):
        self.session.side_effect = [RuntimeError("bad keys"), RuntimeError("no credentials")]
        base = self.base(aws_access_key_id=MagicMock(), aws_secret_access_key=MagicMock())
        self.assertIsNone(base.aws_session)

    def test_aws_deployed(self):
        """Inside AWS, the source of the credentials is the IAM role."""
        base = self.base(aws_deployed=True)
        self.assertEqual(base.aws_access_key_id_source, "overridden by IAM role-based security")
        with patch.dict(os.environ, {"AWS_DEPLOYED": "1"}):
            self.assertTrue(base.is_aws_deployed)

    def test_web_identity(self):
        """With an IAM role for service accounts, the session comes from boto3's default credential chain."""
        base = self.base(web_identity=True)
        self.assertTrue(base.authentication_credentials_are_initialized)
        self.assertEqual(base.aws_access_key_id_source, "IAM role for service accounts")
        with patch.dict(os.environ, WEB_IDENTITY), patch(f"{HELPERS}.base.logger") as logger:
            self.assertTrue(base.is_aws_web_identity_configured)
            self.assertIs(base.aws_session, self.session.return_value)
        self.session.assert_called_with(region_name="us-east-1")
        logger.warning.assert_not_called()

    def test_key_pair_wins_over_web_identity(self):
        """A key pair takes precedence over a web identity, as in boto3's default chain, and is named as the source."""
        base = self.base(web_identity=True, aws_access_key_id=MagicMock(), aws_secret_access_key=MagicMock())
        self.assertEqual(base.aws_access_key_id_source, "smarter_settings")

    def test_web_identity_needs_both_variables(self):
        environment = {"AWS_ROLE_ARN": WEB_IDENTITY["AWS_ROLE_ARN"]}
        with patch.dict(os.environ, environment):
            os.environ.pop("AWS_WEB_IDENTITY_TOKEN_FILE", None)
            self.assertFalse(self.base().is_aws_web_identity_configured)

    def test_identity(self):
        base = self.base(aws_profile="smarter")
        self.session.return_value.client.return_value.get_caller_identity.return_value = IDENTITY
        self.assertEqual(base.identity, IDENTITY)
        self.assertTrue(base.ready)
        self.assertEqual(base.aws_account_id, "123456789012")
        self.assertEqual(base.aws_iam_arn, IDENTITY["Arn"])
        # cached.
        self.session.return_value.client.return_value.get_caller_identity.side_effect = RuntimeError("no")
        self.assertEqual(base.identity, IDENTITY)

    def test_identity_is_not_logged(self):
        """The log says that the identity was fetched, without the id of the AWS account or the user's ARN."""
        base = self.base(aws_profile="smarter")
        self.session.return_value.client.return_value.get_caller_identity.return_value = IDENTITY
        with patch(f"{HELPERS}.base.logger") as logger:
            self.assertEqual(base.identity, IDENTITY)
        logged = str(logger.mock_calls)
        self.assertIn("successfully fetched AWS IAM identity", logged)
        self.assertNotIn(IDENTITY["Account"], logged)
        self.assertNotIn(IDENTITY["UserId"], logged)

    def test_identity_error(self):
        base = self.base(aws_profile="smarter")
        self.session.return_value.client.return_value.get_caller_identity.side_effect = RuntimeError("expired")
        self.assertIsNone(base.identity)

    def test_client(self):
        base = connect(self.base(aws_profile="smarter"), None)
        with self.assertRaises(SmarterAWSError):
            base.client  # pylint: disable=pointless-statement
        base._client_type = "sts"  # pylint: disable=protected-access
        with patch(f"{HELPERS}.base.boto3.Session", BOTO3_SESSION):
            # a session that is not a boto3.Session gives no client.
            base._aws_session = MagicMock()  # pylint: disable=protected-access
            self.assertIsNone(base.client)
            session = MagicMock(spec=BOTO3_SESSION)
            base._aws_session = session  # pylint: disable=protected-access
            self.assertIs(base.client, session.client.return_value)
            base._client = None  # pylint: disable=protected-access
            session.client.side_effect = botocore.exceptions.BotoCoreError()
            self.assertIsNone(base.client)

    def test_client_not_ready(self):
        base = self.base()
        base._client_type = "sts"  # pylint: disable=protected-access
        self.assertIsNone(base.client)

    def test_properties(self):
        base = self.base(aws_profile="smarter", debug_mode=True)
        self.assertEqual(base.aws_profile, "smarter")
        self.assertEqual(base.aws_region, "us-east-1")
        self.assertTrue(base.debug_mode)
        self.assertTrue(base.version)
        self.assertIsNotNone(base.shared_resource_identifier)
        self.assertIsNotNone(base.environment)
        self.assertIsNotNone(base.root_domain)
        self.assertIsNone(base.aws_secret_access_key)
        self.assertEqual(base.aws_secret_access_key_source, "aws_profile")
        self.assertIn("AWSBase", base.formatted_class_name)

    def test_init_info(self):
        with patch(f"{HELPERS}.base.smarter_settings", self.settings()):
            base = AWSBase(aws_region="eu-west-1", debug_mode=True, init_info="test")
        self.assertEqual(base.aws_region, "eu-west-1")


def client_error(code: str) -> botocore.exceptions.ClientError:
    """
    Return an AWS error with a code, as boto3 raises it.

    :param code: The error code, e.g. ``AccessDeniedException``, which is also the message.
    :returns: The exception.
    """
    return botocore.exceptions.ClientError({"Error": {"Code": code, "Message": code}}, "Operation")


class TestAWSEksClusterHealth(AWSTestBase):
    """
    Test the health report of an EKS cluster, from which staff learn why the cluster is in trouble.

    The report combines the cluster, its node groups, its add-ons and EKS's insights. The mock EKS client describes a
    cluster with a configuration issue, a degraded node group that cannot launch instances, an add-on with a newer
    version, and two pages of insights. If one part cannot be read, the report names it in ``errors``, and still
    contains the others. The settings are patched to name the cluster.
    """

    def setUp(self):
        super().setUp()
        self.eks = connect(AWSEks(), MagicMock())
        client = self.eks.client
        client.describe_cluster.return_value = {
            "cluster": {
                "name": "cluster",
                "status": "ACTIVE",
                "version": "1.33",
                "platformVersion": "eks.9",
                "health": {
                    "issues": [{"code": "Ec2SubnetInvalidConfiguration", "message": "subnet", "resourceIds": ["s-1"]}]
                },
            }
        }
        pages = {
            "list_nodegroups": [{"nodegroups": ["default"]}],
            "list_addons": [{"addons": ["coredns"]}],
        }
        client.get_paginator.side_effect = lambda name: Paginator(lambda clusterName: pages[name])
        client.describe_nodegroup.return_value = {
            "nodegroup": {
                "nodegroupName": "default",
                "status": "DEGRADED",
                "scalingConfig": {"desiredSize": 3, "minSize": 3, "maxSize": 15},
                "instanceTypes": ["t3.xlarge"],
                "capacityType": "SPOT",
                "releaseVersion": "1.33.0-20261001",
                "health": {
                    "issues": [
                        {"code": "AsgInstanceLaunchFailures", "message": "no capacity", "resourceIds": ["i-1", "i-2"]},
                        "not an issue",
                    ]
                },
            }
        }
        client.describe_addon.return_value = {
            "addon": {"addonName": "coredns", "addonVersion": "v1.11.4-eksbuild.2", "status": "ACTIVE"}
        }
        client.describe_addon_versions.return_value = {
            "addons": [
                {"addonVersions": [{"addonVersion": "v1.9.3-eksbuild.1"}, {"addonVersion": "v1.11.10-eksbuild.1"}]}
            ]
        }
        client.list_insights.side_effect = [
            {
                "insights": [
                    {
                        "name": "Deprecated APIs removed in Kubernetes v1.34",
                        "category": "UPGRADE_READINESS",
                        "kubernetesVersion": "1.34",
                        "insightStatus": {"status": "WARNING", "reason": "deprecated api in use"},
                    }
                ],
                "nextToken": "page-2",
            },
            {
                "insights": [
                    {
                        "name": "Kubelet version skew",
                        "category": "UPGRADE_READINESS",
                        "insightStatus": {"status": "PASSING"},
                    }
                ]
            },
        ]
        settings = patch(f"{HELPERS}.eks.smarter_settings")
        self.settings = settings.start()
        self.addCleanup(settings.stop)
        self.settings.subsystem_k8s_cluster_name = "cluster"

    def test_get_cluster_health(self):
        health = self.eks.get_cluster_health()
        self.assertEqual(
            (health.name, health.status, health.version, health.platform_version),
            ("cluster", "ACTIVE", "1.33", "eks.9"),
        )
        self.assertEqual(health.issues[0].resources, ("s-1",))
        group = health.nodegroups[0]
        self.assertEqual(
            (group.status, group.desired_size, group.max_size, group.capacity_type), ("DEGRADED", 3, 15, "SPOT")
        )
        self.assertEqual(group.issues[0].code, "AsgInstanceLaunchFailures")
        self.assertEqual(len(group.issues), 1, "an issue that is not an object is ignored")
        addon = health.addons[0]
        self.assertEqual(addon.latest_version, "v1.11.10-eksbuild.1", "versions compare by their numbers")
        self.assertTrue(addon.update_available)
        self.assertEqual([insight.status for insight in health.insights], ["WARNING", "PASSING"], "both pages")
        self.assertEqual(self.eks.client.list_insights.call_args_list[1].kwargs["nextToken"], "page-2")
        self.eks.client.describe_addon_versions.assert_called_once_with(addonName="coredns", kubernetesVersion="1.33")
        self.assertEqual(health.errors, [])

    def test_parts_that_cannot_be_read(self):
        """A part that fails is named in errors, and the others are still read."""
        self.eks.client.list_insights.side_effect = client_error("AccessDeniedException")
        self.eks.client.describe_addon_versions.side_effect = client_error("AccessDeniedException")
        health = self.eks.get_cluster_health()
        self.assertEqual(health.errors, ["insights: AccessDeniedException"])
        self.assertIsNone(health.addons[0].latest_version, "an add-on without its versions is still described")
        self.assertFalse(health.addons[0].update_available)
        self.assertEqual(len(health.nodegroups), 1)
        self.eks.client.describe_nodegroup.side_effect = client_error("ResourceNotFoundException")
        self.eks.client.describe_addon.side_effect = client_error("ThrottlingException")
        health = self.eks.get_cluster_health()
        self.assertIn("nodegroups: ResourceNotFoundException", health.errors)
        self.assertIn("addons: ThrottlingException", health.errors)

    def test_no_addon_versions(self):
        self.eks.client.describe_addon_versions.return_value = {"addons": []}
        self.assertIsNone(self.eks.get_cluster_health().addons[0].latest_version)

    def test_not_ready(self):
        with patch.object(AWSEks, "ready", new_callable=PropertyMock, return_value=False):
            with self.assertRaises(AWSNotReadyError):
                AWSEks().get_cluster_health()
        self.settings.subsystem_k8s_cluster_name = None
        with patch.object(AWSEks, "_cluster_name_warned", True):
            with self.assertRaises(AWSNotReadyError):
                self.eks.get_cluster_health()

    def test_provider(self):
        """The provider returns the EKS helper's report, and converts its errors to the platform's exceptions."""
        provider = self.aws_provider()
        provider._eks = self.eks  # pylint: disable=protected-access
        self.assertEqual(provider.get_kubernetes_cluster_health().name, "cluster")
        self.eks.client.describe_cluster.side_effect = client_error("ResourceNotFoundException")
        with self.assertRaises(SmarterInfrastructureError):
            provider.get_kubernetes_cluster_health()
        with self.assertRaises(InfrastructureNotReadyError):
            AWSProvider().get_kubernetes_cluster_health()
