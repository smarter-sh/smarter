"""
Test :mod:`smarter.apps.core.infrastructure.services.kubernetes`.

kubectl never runs: ``subprocess.run`` is replaced by :class:`FakeKubectl`, which answers like
kubectl, and the kubeconfig comes from the in-memory provider.
"""

import os
import subprocess
import tempfile
from typing import Optional
from unittest.mock import patch

from smarter.apps.core.infrastructure.exceptions import (
    InfrastructureConfigurationError,
    KubernetesServiceError,
)
from smarter.apps.core.infrastructure.services import (
    InMemoryKubernetesService,
    KubectlKubernetesService,
    configure_kubernetes,
    get_kubernetes,
    infrastructure,
)
from smarter.apps.core.infrastructure.services.kubernetes import (
    billable_resources,
    in_cluster_server,
    kubectl_namespace_problem,
    manifest_kinds,
    matches_selector,
    redacted_manifest,
    traefik_router_middlewares,
)
from smarter.apps.core.infrastructure.signals import (
    billable_resource_created,
    billable_resource_creating,
    billable_resource_destroyed,
    infrastructure_connected,
    infrastructure_connection_failed,
    resource_applied,
)
from smarter.lib import json
from smarter.lib.typing import SmarterDictType, required

from .base import InfrastructureTestBase

MODULE = "smarter.apps.core.infrastructure.services.kubernetes"
NAMESPACE = "smarter-platform-test"

NOT_FOUND_STDERR = f'Error from server (NotFound): namespaces "{NAMESPACE}" not found'
"""Kubectl's stderr for a namespace that doesn't exist."""

UNAUTHORIZED_STDERR = (
    'E1128 16:00:48.000000 memcache.go:265] "Unhandled Error" '
    'err="the server has asked for the client to provide credentials"\n'
    "error: You must be logged in to the server (the server has asked for the client to provide credentials)"
)
"""Kubectl's stderr when the cluster refused its token, as a worker logged it on prod (#1105)."""

FORBIDDEN_STDERR = (
    f'Error from server (Forbidden): namespaces "{NAMESPACE}" is forbidden: User '
    '"system:serviceaccount:smarter:smarter-worker" cannot get resource "namespaces" in API group ""'
)
"""Kubectl's stderr when its credentials aren't allowed to read the namespace."""

UNREACHABLE_STDERR = "Unable to connect to the server: dial tcp 10.0.0.1:443: i/o timeout"
"""Kubectl's stderr when the api server can't be reached."""

INGRESS_MANIFEST = """
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
  name: app.example.com
"""

QDRANT_MANIFEST = """
apiVersion: v1
kind: Service
metadata:
  name: qdrant
spec:
  type: ClusterIP
---
apiVersion: apps/v1
kind: StatefulSet
metadata:
  name: qdrant
spec:
  volumeClaimTemplates:
  - metadata:
      name: storage
---
apiVersion: v1
kind: Service
metadata:
  name: public
spec:
  type: LoadBalancer
---
apiVersion: v1
kind: PersistentVolumeClaim
metadata:
  name: models
"""


def completed(returncode: int = 0, stdout: str = "", stderr: str = "") -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess(args=["kubectl"], returncode=returncode, stdout=stdout, stderr=stderr)


class FakeKubectl:
    """Answers kubectl commands from a dict of resources, keyed by (kind, name)."""

    def __init__(self):
        self.resources: dict[tuple[str, str], SmarterDictType] = {("namespace", NAMESPACE): {"kind": "Namespace"}}
        self.commands: list[list[str]] = []
        self.applied: list[str] = []
        self.fail: Optional[str] = None

    def __call__(self, command, input=None, **kwargs):  # pylint: disable=redefined-builtin
        self.commands.append(command)
        args = command[1:]
        if self.fail:
            return completed(1, stderr=self.fail)
        verb = args[0]
        if verb == "apply":
            self.applied.append(input)
            return completed(stdout="applied")
        if verb == "get" and "/" in args[1]:
            return self._get_several(args)
        if verb == "get":
            return self._get(args)
        if verb == "delete":
            return self._delete(args)
        if verb == "logs":
            return completed(stdout="line 1\nline 2\n")
        return completed(1, stderr=f"unknown command {verb}")

    def _get_several(self, args: list[str]) -> subprocess.CompletedProcess:
        """
        Answer ``kubectl get`` of several resources, as kind/name, which kubectl returns as a List.

        :param args: The command's arguments, after ``kubectl``.
        :returns: The List of the resources that exist.
        """
        items = []
        for ref in (arg for arg in args[1:] if "/" in arg and not arg.startswith("-")):
            kind, name = ref.split("/", 1)
            resource = self.resources.get((kind, name))
            if resource is not None:
                items.append({**resource, "metadata": {"name": name}})
        return completed(stdout=json.dumps({"kind": "List", "items": items}))

    def _get(self, args: list[str]) -> subprocess.CompletedProcess:
        """
        Answer ``kubectl get`` of one resource by kind and name, or of every resource of a kind.

        :param args: The command's arguments, after ``kubectl``.
        :returns: The resource, an empty answer or an error if it doesn't exist, or the kind's items.
        """
        kind, rest = args[1], args[2:]
        if rest and not rest[0].startswith("-"):
            resource = self.resources.get((kind, rest[0]))
            if resource is None:
                if "--ignore-not-found" in rest:
                    return completed(stdout="")
                return completed(1, stderr=f'{kind} "{rest[0]}" not found')
            return completed(stdout=json.dumps(resource))
        items = [r for (k, _), r in self.resources.items() if k == kind]
        return completed(stdout=json.dumps({"items": items}))

    def _delete(self, args: list[str]) -> subprocess.CompletedProcess:
        """
        Answer ``kubectl delete``: remove the named resource of each of the comma-separated kinds.

        :param args: The command's arguments, after ``kubectl``.
        :returns: Success.
        """
        for kind in args[1].split(","):
            if len(args) > 2 and not args[2].startswith("-"):
                self.resources.pop((kind, args[2]), None)
        return completed()


class KubernetesTestBase(InfrastructureTestBase):
    def setUp(self):
        super().setUp()
        self.kubectl = FakeKubectl()
        patcher = patch(f"{MODULE}.subprocess.run", side_effect=self.kubectl)
        patcher.start()
        self.addCleanup(patcher.stop)
        settings = patch(f"{MODULE}.smarter_settings")
        self.settings = settings.start()
        self.settings.environment_namespace = NAMESPACE
        self.settings.data_directory = "/tmp"  # nosec B108
        self.addCleanup(settings.stop)
        self.kubernetes = KubectlKubernetesService(provider=self.provider, allow_in_tests=True)


class TestKubernetesReadiness(KubernetesTestBase):
    """Test that the cluster is ready once kubectl is configured and the namespace exists."""

    def test_ready(self):
        events = self.capture(infrastructure_connected, infrastructure_connection_failed)
        with self.assertLogs(MODULE, level="INFO") as logs:
            self.assertTrue(self.kubernetes.ready)
        self.assertTrue(self.kubernetes.ready)
        # it says once that it connected, and to which namespace.
        connected = [line for line in logs.output if "kubectl connected to the cluster" in line]
        self.assertEqual(len(connected), 1)
        self.assertIn(NAMESPACE, connected[0])
        # the kubeconfig is written once, and connected is sent once.
        self.assertEqual(self.provider.kubeconfig_updates, 1)
        self.assertEqual(len(self.sent(events, infrastructure_connected)), 1)

    def test_not_configured(self):
        events = self.capture(infrastructure_connection_failed)
        self.provider.ready = False
        self.assertFalse(self.kubernetes.ready)
        self.assertIn("not configured", self.sent(events, infrastructure_connection_failed)[0]["error"])

    def test_namespace_missing(self):
        events = self.capture(infrastructure_connection_failed)
        del self.kubectl.resources[("namespace", NAMESPACE)]
        self.assertFalse(self.kubernetes.ready)
        self.assertFalse(self.kubernetes.verify_namespace(NAMESPACE))
        error = self.sent(events, infrastructure_connection_failed)[0]["error"]
        self.assertEqual(error, f"the namespace {NAMESPACE} does not exist")
        self.assertEqual(self.kubernetes.namespace_unverified_reason, error)

    def test_refused_credentials(self):
        """Credentials that the cluster refuses are reported as such, not as a missing namespace (#1105)."""
        events = self.capture(infrastructure_connection_failed)
        self.kubectl.fail = UNAUTHORIZED_STDERR
        self.assertFalse(self.kubernetes.ready)
        error = self.sent(events, infrastructure_connection_failed)[0]["error"]
        self.assertIn("the cluster refused kubectl's credentials (Unauthorized)", error)
        self.assertNotIn("does not exist", error)
        # once kubectl works again, the namespace is read again, and the reason is cleared.
        self.kubectl.fail = None
        self.assertTrue(self.kubernetes.ready)
        self.assertIsNone(self.kubernetes.namespace_unverified_reason)

    def test_namespace_problem_without_kubectl(self):
        """Without a kubeconfig, or in the unit tests, the reason says so, and kubectl doesn't run."""
        self.provider.ready = False
        self.assertEqual(self.kubernetes.namespace_problem(NAMESPACE), "kubectl is not configured for the cluster")
        refused = KubectlKubernetesService()
        with patch(f"{MODULE}.in_cluster_server", return_value=None):
            problem = refused.namespace_problem(NAMESPACE)
        self.assertIn("unit tests", str(problem))
        self.assertEqual(self.kubectl.commands, [])

    def test_kubectl_namespace_problem(self):
        """Kubectl's stderr names why the namespace couldn't be read; an unknown failure names every cause."""
        cases = {
            NOT_FOUND_STDERR: f"the namespace {NAMESPACE} does not exist",
            UNAUTHORIZED_STDERR: "refused kubectl's credentials (Unauthorized)",
            "error: You must be logged in to the server (Unauthorized)": "(Unauthorized)",
            FORBIDDEN_STDERR: f"not allowed to read the namespace {NAMESPACE} (Forbidden)",
            UNREACHABLE_STDERR: "could not reach the cluster's api server",
            "The connection to the server 10.0.0.1:443 was refused": "could not reach the cluster's api server",
            "error: something unexpected": "it does not exist, or the cluster refused kubectl's credentials",
            "": "it does not exist, or the cluster refused kubectl's credentials",
        }
        for stderr, expected in cases.items():
            with self.subTest(stderr=stderr):
                self.assertIn(expected, kubectl_namespace_problem(NAMESPACE, stderr))

    def test_without_provider(self):
        """A cluster whose kubeconfig is already in place needs no provider."""
        kubernetes = KubectlKubernetesService(allow_in_tests=True)
        self.assertEqual(kubernetes.provider_name, "kubectl")
        with self.assertLogs(MODULE, level="INFO") as logs:
            self.assertTrue(kubernetes.ready)
        self.assertIn("the kubeconfig that is already in place", "\n".join(logs.output))

    def test_refused_in_unit_tests(self):
        """Kubectl is refused in the unit tests, unless allowed: the containers' kubeconfig is real."""
        kubernetes = KubectlKubernetesService(provider=self.provider)
        self.assertFalse(kubernetes.ready)
        with self.assertRaises(InfrastructureConfigurationError):
            kubernetes._kubectl("version")  # pylint: disable=protected-access
        self.assertEqual(self.kubectl.commands, [])

    def test_provider_refuses_kubeconfig(self):
        with patch.object(self.provider, "update_kubeconfig", side_effect=InfrastructureConfigurationError("no")):
            self.assertFalse(self.kubernetes.configured)

    def test_kubeconfig(self):
        self.assertEqual(self.kubernetes.kubeconfig_path, "/tmp/.kube/config")  # nosec B108
        with patch(f"{MODULE}.get_readonly_yaml_file", return_value={"apiVersion": "v1"}) as read:
            self.assertEqual(self.kubernetes.kubeconfig, {"apiVersion": "v1"})
            self.assertEqual(self.kubernetes.kubeconfig, {"apiVersion": "v1"})
        read.assert_called_once()

    def test_invalid_json(self):
        with patch(f"{MODULE}.subprocess.run", return_value=completed(stdout="{not json")):
            self.assertIsNone(self.kubernetes._kubectl_json("get", "x"))  # pylint: disable=protected-access


class TestKubernetesResources(KubernetesTestBase):
    """Test the resource operations."""

    def test_apply_manifest(self):
        events = self.capture(resource_applied, billable_resource_creating)
        self.kubernetes.apply_manifest(INGRESS_MANIFEST)
        self.assertEqual(self.kubectl.applied, [INGRESS_MANIFEST])
        self.assertEqual(self.sent(events, resource_applied)[0]["kinds"], ["Ingress"])
        self.assertEqual(self.sent(events, billable_resource_creating), [])

    def test_apply_manifest_logs_redacted_manifest(self):
        """The manifest is logged without its Secrets' values, and applied with them."""
        manifest = "apiVersion: v1\nkind: Secret\nmetadata:\n  name: llmhost\nstringData:\n  api-key: sk-test-value\n"
        with patch(f"{MODULE}.logger") as logger:
            self.kubernetes.apply_manifest(manifest)
        self.assertEqual(self.kubectl.applied, [manifest])
        self.assertNotIn("sk-test-value", str(logger.mock_calls))

    def test_apply_billable_manifest(self):
        """A manifest's volumes and load balancers are announced as billable resources."""
        events = self.capture(billable_resource_creating, billable_resource_created)
        self.kubernetes.apply_manifest(QDRANT_MANIFEST)
        created = [(e["resource_type"], e["resource_name"]) for e in self.sent(events, billable_resource_created)]
        self.assertEqual(
            created,
            [
                ("kubernetes.statefulset", "qdrant"),
                ("kubernetes.service", "public"),
                ("kubernetes.persistentvolumeclaim", "models"),
            ],
        )
        self.assertEqual(len(self.sent(events, billable_resource_creating)), 3)

    def test_apply_rejected(self):
        self.assertTrue(self.kubernetes.ready)
        self.kubectl.fail = "admission webhook denied"
        with self.assertRaises(KubernetesServiceError):
            self.kubernetes.apply_manifest(INGRESS_MANIFEST)

    def test_apply_when_not_ready(self):
        self.provider.ready = False
        self.kubernetes.apply_manifest(INGRESS_MANIFEST)
        self.assertEqual(self.kubectl.applied, [])

    def test_get_and_list(self):
        self.kubectl.resources[("deployment", "app")] = {"kind": "Deployment", "metadata": {"name": "app"}}
        self.assertEqual(
            required(self.kubernetes.get_resource("deployment", "app", NAMESPACE), "app")["kind"], "Deployment"
        )
        self.assertIsNone(self.kubernetes.get_resource("deployment", "nope", NAMESPACE))
        self.assertEqual(len(self.kubernetes.list_resources("deployment", NAMESPACE, selector="app=x")), 1)
        list_command = self.kubectl.commands[-1]
        self.assertEqual(list_command[list_command.index("-l") + 1], "app=x")

    def test_delete(self):
        self.kubectl.resources[("ingress", "app.example.com")] = {"kind": "Ingress"}
        self.assertTrue(self.kubernetes.delete_ingress("app.example.com", NAMESPACE))
        self.assertNotIn(("ingress", "app.example.com"), self.kubectl.resources)
        self.assertTrue(self.kubernetes.delete_secret("app.example.com-tls", NAMESPACE))
        self.assertTrue(self.kubernetes.delete_certificate("app.example.com-tls", NAMESPACE))

    def test_cluster_scoped_kind(self):
        """A cluster-scoped kind, e.g. a ClusterIssuer, is read and deleted with no namespace."""
        self.kubectl.resources[("clusterissuer", "example.com")] = {"kind": "ClusterIssuer"}
        issuer = self.kubernetes.get_resource("clusterissuer", "example.com", None)
        self.assertEqual(required(issuer, "example.com")["kind"], "ClusterIssuer")
        self.assertNotIn("-n", self.kubectl.commands[-1])
        self.assertTrue(self.kubernetes.delete_resource("clusterissuer", "example.com", None))
        self.assertNotIn("-n", self.kubectl.commands[-1])
        self.assertNotIn(("clusterissuer", "example.com"), self.kubectl.resources)

    def test_delete_billable(self):
        events = self.capture(billable_resource_destroyed)
        self.assertTrue(self.kubernetes.delete_resource("persistentvolumeclaim", "models", NAMESPACE))
        self.assertTrue(self.kubernetes.delete_resources(["statefulset", "persistentvolumeclaim"], NAMESPACE, "a=b"))
        destroyed = [(e["resource_type"], e["resource_name"]) for e in self.sent(events, billable_resource_destroyed)]
        self.assertEqual(
            destroyed,
            [("kubernetes.persistentvolumeclaim", "models"), ("kubernetes.persistentvolumeclaim", "a=b")],
        )

    def test_delete_requires_a_selector(self):
        with self.assertRaises(KubernetesServiceError):
            self.kubernetes.delete_resources(["deployment"], NAMESPACE, "")

    def test_failures(self):
        self.assertTrue(self.kubernetes.ready)
        self.kubectl.fail = "forbidden"
        self.assertFalse(self.kubernetes.delete_resource("secret", "x", NAMESPACE))
        self.assertFalse(self.kubernetes.delete_resources(["secret"], NAMESPACE, "a=b"))
        self.assertIsNone(self.kubernetes.get_resource("secret", "x", NAMESPACE))
        self.assertEqual(self.kubernetes.list_resources("pods", NAMESPACE), [])
        self.assertIn("forbidden", required(self.kubernetes.get_pod_logs(NAMESPACE, "a=b"), "logs"))

    def test_not_ready(self):
        self.provider.ready = False
        self.assertIsNone(self.kubernetes.get_resource("secret", "x", NAMESPACE))
        self.assertEqual(self.kubernetes.list_resources("pods", NAMESPACE), [])
        self.assertFalse(self.kubernetes.delete_resource("secret", "x", NAMESPACE))
        self.assertFalse(self.kubernetes.delete_resources(["secret"], NAMESPACE, "a=b"))
        self.assertIsNone(self.kubernetes.get_pod_logs(NAMESPACE, "a=b"))

    def test_get_pod_logs(self):
        self.assertEqual(self.kubernetes.get_pod_logs(NAMESPACE, "a=b", container="engine", tail=5), "line 1\nline 2\n")
        command = self.kubectl.commands[-1]
        self.assertEqual(command[-2:], ["-c", "engine"])
        self.assertIn("5", command)


class TestBearerToken(KubernetesTestBase):
    """Test that kubectl uses the provider's bearer token, which is reused until it expires."""

    def test_without_a_token(self):
        """A provider without a token leaves kubectl to authenticate with its kubeconfig."""
        self.kubernetes.get_resource("ingress", "app", NAMESPACE)
        self.assertNotIn("--token", self.kubectl.commands[-1])

    def test_token_is_reused_until_it_expires(self):
        with patch.object(
            self.provider, "get_kubernetes_token", side_effect=[("one", 1000.0), ("two", 2000.0)]
        ) as get_token:
            with patch(f"{MODULE}.time.time", return_value=500.0):
                self.kubernetes.get_resource("ingress", "app", NAMESPACE)
                self.kubernetes.get_resource("secret", "app-tls", NAMESPACE)
            self.assertEqual(get_token.call_count, 1)
            self.assertEqual(self.kubectl.commands[-1][-2:], ["--token", "one"])
            with patch(f"{MODULE}.time.time", return_value=1000.0):
                self.kubernetes.get_resource("ingress", "app", NAMESPACE)
            self.assertEqual(get_token.call_count, 2)
            self.assertEqual(self.kubectl.commands[-1][-2:], ["--token", "two"])

    def test_token_is_not_logged(self):
        """A failed kubectl call logs its arguments, but never the token."""
        with (
            patch.object(self.provider, "get_kubernetes_token", return_value=("secret-token", float("inf"))),
            self.assertLogs(level="WARNING") as logs,
        ):
            self.assertTrue(self.kubernetes.ready)
            self.kubectl.fail = "forbidden"
            self.kubernetes.get_resources([("ingress", "app")], NAMESPACE)
        self.assertIn("--token", self.kubectl.commands[-1])
        self.assertNotIn("secret-token", "\n".join(logs.output))


class TestInCluster(KubernetesTestBase):
    """Test that kubectl authenticates as the pod's ServiceAccount in a cluster, and not with the provider."""

    def setUp(self):
        super().setUp()
        directory = tempfile.TemporaryDirectory()  # pylint: disable=consider-using-with
        self.addCleanup(directory.cleanup)
        self.directory = directory.name
        self.write_token("first-token")
        patcher = patch(f"{MODULE}.SERVICE_ACCOUNT_DIRECTORY", self.directory)
        patcher.start()
        self.addCleanup(patcher.stop)
        environment = patch.dict(os.environ, {"KUBERNETES_SERVICE_HOST": "10.0.0.1", "KUBERNETES_SERVICE_PORT": "443"})
        environment.start()
        self.addCleanup(environment.stop)

    def write_token(self, token: str) -> None:
        with open(os.path.join(self.directory, "token"), "w", encoding="utf-8") as token_file:
            token_file.write(token + "\n")

    def test_in_cluster_server(self):
        self.assertEqual(in_cluster_server(), "https://10.0.0.1:443")
        with patch.dict(os.environ, {"KUBERNETES_SERVICE_HOST": "fd00::1"}):
            self.assertEqual(in_cluster_server(), "https://[fd00::1]:443")

    def test_not_in_cluster(self):
        """Outside a pod, or in a pod without a token, kubectl uses the provider's credentials."""
        with patch.dict(os.environ, {}):
            os.environ.pop("KUBERNETES_SERVICE_HOST")
            self.assertIsNone(in_cluster_server())
        os.remove(os.path.join(self.directory, "token"))
        self.assertIsNone(in_cluster_server())

    def test_service_account(self):
        """The provider writes no kubeconfig and creates no token: the ServiceAccount's are used."""
        with (
            patch.object(self.provider, "get_kubernetes_token") as get_token,
            self.assertLogs(MODULE, level="INFO") as logs,
        ):
            self.assertTrue(self.kubernetes.ready)
            self.kubernetes.get_resource("ingress", "app", NAMESPACE)
        get_token.assert_not_called()
        self.assertEqual(self.provider.kubeconfig_updates, 0)
        command = self.kubectl.commands[-1]
        self.assertEqual(command[command.index("--server") + 1], "https://10.0.0.1:443")
        certificate_authority = command[command.index("--certificate-authority") + 1]
        self.assertEqual(certificate_authority, os.path.join(self.directory, "ca.crt"))
        self.assertEqual(command[-2:], ["--token", "first-token"])
        self.assertIn("authenticates with the pod's ServiceAccount", "\n".join(logs.output))

    def test_token_is_read_on_every_call(self):
        """The kubelet rotates the token, so a new one is used as soon as it is written."""
        self.kubernetes.get_resource("ingress", "app", NAMESPACE)
        self.write_token("second-token")
        self.kubernetes.get_resource("ingress", "app", NAMESPACE)
        self.assertEqual(self.kubectl.commands[-1][-2:], ["--token", "second-token"])

    def test_token_is_not_logged(self):
        with self.assertLogs(level="WARNING") as logs:
            self.kubectl.fail = "forbidden"
            self.kubernetes.get_resources([("ingress", "app")], NAMESPACE)
        self.assertNotIn("first-token", "\n".join(logs.output))


class TestIngressResources(KubernetesTestBase):
    """Test the ingress operations that LLMClient deployments use."""

    def add_ingress(self, certificate_ready: str = "True"):
        hostname = "app.example.com"
        self.kubectl.resources[("ingress", hostname)] = {"kind": "Ingress"}
        self.kubectl.resources[("secret", f"{hostname}-tls")] = {"kind": "Secret"}
        self.kubectl.resources[("certificate", f"{hostname}-tls")] = {
            "kind": "Certificate",
            "status": {"conditions": [{"type": "Ready", "status": certificate_ready}]},
        }
        return hostname

    def test_verify_ingress_resources(self):
        hostname = self.add_ingress()
        self.assertEqual(
            self.kubernetes.verify_ingress_resources(hostname, NAMESPACE, max_attempts=1), (True, True, True)
        )

    def test_verify_ingress_resources_in_one_call(self):
        """The Ingress, Certificate and Secret are fetched with one kubectl call, which fetches one cluster token."""
        hostname = self.add_ingress()
        self.assertTrue(self.kubernetes.ready)
        self.kubectl.commands.clear()
        self.kubernetes.verify_ingress_resources(hostname, NAMESPACE, max_attempts=1)
        self.assertEqual(len(self.kubectl.commands), 1)
        self.assertEqual(
            self.kubectl.commands[0][2:5],
            [f"ingress/{hostname}", f"certificate/{hostname}-tls", f"secret/{hostname}-tls"],
        )

    def test_get_resources_falls_back(self):
        """If the one kubectl call fails, each resource is fetched in turn."""
        hostname = self.add_ingress()
        self.assertTrue(self.kubernetes.ready)
        kubectl = self.kubectl

        def fail_multiple(command, input=None, **kwargs):  # pylint: disable=redefined-builtin
            if command[1] == "get" and "/" in command[2]:
                return completed(1, stderr="the server doesn't have a resource type")
            return kubectl(command, input=input, **kwargs)

        with patch(f"{MODULE}.subprocess.run", side_effect=fail_multiple):
            result = self.kubernetes.verify_ingress_resources(hostname, NAMESPACE, max_attempts=1)
        self.assertEqual(result, (True, True, True))

    def test_get_resources_output(self):
        """An empty answer finds nothing, invalid json finds nothing, and a single resource is accepted."""
        self.assertEqual(self.kubernetes.get_resources([], NAMESPACE), {})
        resources = [("ingress", "app.example.com")]
        for stdout, expected in (
            ("", {}),
            ("{not json", {}),
            (
                json.dumps({"kind": "Ingress", "metadata": {"name": "app.example.com"}}),
                {("ingress", "app.example.com"): {"kind": "Ingress", "metadata": {"name": "app.example.com"}}},
            ),
        ):
            with patch(f"{MODULE}.subprocess.run", return_value=completed(stdout=stdout)):
                self.assertEqual(self.kubernetes.get_resources(resources, NAMESPACE), expected)

    def test_certificate_not_ready(self):
        """A certificate that is not issued is checked again, up to max_attempts times."""
        hostname = self.add_ingress(certificate_ready="False")
        with patch.object(self.kubernetes, "_sleep") as sleep:
            result = self.kubernetes.verify_ingress_resources(hostname, NAMESPACE, max_attempts=3)
        self.assertEqual(result, (True, False, True))
        self.assertEqual(sleep.call_count, 2)

    def test_certificate_not_ready_logs_why(self):
        """The log has cert-manager's reason and message for a certificate that is not issued (issue #1336)."""
        self.kubectl.resources[("certificate", "app-tls")] = {
            "kind": "Certificate",
            "status": {
                "conditions": [
                    {"type": "Issuing", "status": "True", "reason": "Requested", "message": "Issuing a certificate"},
                    {
                        "type": "Ready",
                        "status": "False",
                        "reason": "DoesNotExist",
                        "message": "Issuing certificate as Secret does not exist",
                    },
                ]
            },
        }
        with self.assertLogs(MODULE, level="WARNING") as logs:
            self.assertFalse(self.kubernetes.verify_certificate("app-tls", NAMESPACE))
        output = "\n".join(logs.output)
        self.assertIn(
            "is not ready: False, reason: DoesNotExist, message: Issuing certificate as Secret does not exist", output
        )

    def test_missing_resources(self):
        self.assertEqual(
            self.kubernetes.verify_ingress_resources("missing.example.com", NAMESPACE, max_attempts=1),
            (False, False, False),
        )
        self.kubectl.resources[("certificate", "bare-tls")] = {"kind": "Certificate"}
        self.assertFalse(self.kubernetes.verify_certificate("bare-tls", NAMESPACE))

    def test_delete_ingress_resources(self):
        hostname = self.add_ingress()
        self.assertEqual(self.kubernetes.delete_ingress_resources(hostname, NAMESPACE), (True, True, True))
        self.assertEqual(set(self.kubectl.resources), {("namespace", NAMESPACE)})


class TestFindResources(KubernetesTestBase):
    """Test find_resources(), which tells a kind with no resources from one that could not be listed."""

    def test_find_resources(self):
        self.kubectl.resources[("node", "node-1")] = {"metadata": {"name": "node-1"}}
        self.assertEqual(self.kubernetes.find_resources("node"), [{"metadata": {"name": "node-1"}}])
        self.assertEqual(self.kubectl.commands[-1][1:5], ["get", "node", "-o", "json"])
        self.assertEqual(self.kubernetes.find_resources("ingress", NAMESPACE), [])
        self.assertEqual(self.kubectl.commands[-1][1:5], ["get", "ingress", "-n", NAMESPACE])

    def test_cannot_list(self):
        self.assertTrue(self.kubernetes.ready)
        self.kubectl.fail = 'the server doesn\'t have a resource type "certificate"'
        self.assertIsNone(self.kubernetes.find_resources("certificate", NAMESPACE))
        self.kubectl.fail = None
        for stdout in ("{not json", "[]", '{"items": "x"}'):
            with self.subTest(stdout=stdout):
                with patch(f"{MODULE}.subprocess.run", return_value=completed(stdout=stdout)):
                    self.assertIsNone(self.kubernetes.find_resources("node"))

    def test_not_ready(self):
        self.provider.ready = False
        kubernetes = KubectlKubernetesService(provider=self.provider, allow_in_tests=True)
        self.assertIsNone(kubernetes.find_resources("node"))


class TestBillableResources(InfrastructureTestBase):
    """Test billable_resources() and manifest_kinds()."""

    def test_billable_resources(self):
        self.assertEqual(
            billable_resources(QDRANT_MANIFEST),
            [("statefulset", "qdrant"), ("service", "public"), ("persistentvolumeclaim", "models")],
        )
        self.assertEqual(billable_resources(INGRESS_MANIFEST), [])
        self.assertEqual(billable_resources("{not: [valid"), [])

    def test_manifest_kinds(self):
        self.assertEqual(
            manifest_kinds(QDRANT_MANIFEST), ["Service", "StatefulSet", "Service", "PersistentVolumeClaim"]
        )
        self.assertEqual(manifest_kinds("{not: [valid"), [])

    def test_redacted_manifest(self):
        """A Secret's values are redacted before the manifest is logged, and other resources are unchanged."""
        manifest = (
            "apiVersion: v1\nkind: Secret\nmetadata:\n  name: llmhost\n"
            "stringData:\n  api-key: sk-test-value\ndata:\n  token: c2stdGVzdA==\n"
            "---\napiVersion: v1\nkind: Service\nmetadata:\n  name: qdrant\n"
        )
        redacted = redacted_manifest(manifest)
        self.assertNotIn("sk-test-value", redacted)
        self.assertNotIn("c2stdGVzdA==", redacted)
        self.assertIn("api-key: <redacted>", redacted)
        self.assertIn("name: qdrant", redacted)
        self.assertNotIn("sk-test-value", redacted_manifest("{value: [sk-test-value"))


class TestTraefikRouterMiddlewares(InfrastructureTestBase):
    """Test traefik_router_middlewares()."""

    def test_names_every_middleware_in_the_namespace(self):
        """The https redirect and the per-client limits, in that order, each as the CRD provider names it."""
        self.assertEqual(
            traefik_router_middlewares("smarter-platform-test"),
            "smarter-platform-test-https-redirect@kubernetescrd,"
            "smarter-platform-test-ratelimit@kubernetescrd,"
            "smarter-platform-test-inflightreq@kubernetescrd",
        )


class TestConfigureKubernetes(InfrastructureTestBase):
    """Test that the Kubernetes service can be replaced, and is kept between calls."""

    def test_default(self):
        kubernetes = get_kubernetes()
        assert isinstance(kubernetes, KubectlKubernetesService)
        self.assertIs(kubernetes.provider, self.provider)
        self.assertIs(get_kubernetes(), kubernetes)
        self.assertIs(infrastructure.kubernetes, kubernetes)

    def test_rebuilt_for_another_provider(self):
        first = get_kubernetes()
        self.setUp_other_provider()
        self.assertIsNot(get_kubernetes(), first)

    def setUp_other_provider(self):  # pylint: disable=invalid-name
        # pylint: disable=import-outside-toplevel
        from smarter.apps.core.infrastructure.providers import configure_provider
        from smarter.apps.core.infrastructure.providers.memory import InMemoryProvider

        other = InMemoryProvider()
        configure_provider(lambda: other)

    def test_configure(self):
        fake = KubectlKubernetesService(allow_in_tests=True)
        configure_kubernetes(lambda: fake)
        self.assertIs(get_kubernetes(), fake)
        self.assertIs(get_kubernetes(), fake)
        configure_kubernetes(None)
        self.assertIsNot(get_kubernetes(), fake)


def labeled(kind: str, name: str, namespace: str, **labels: str) -> SmarterDictType:
    """A resource with labels, as kubectl get -o json returns it."""
    return {"kind": kind, "metadata": {"name": name, "namespace": namespace, "labels": labels}}


class TestInMemoryKubernetesService(InfrastructureTestBase):
    """Test InMemoryKubernetesService, the in-memory cluster of the tests."""

    def setUp(self):
        super().setUp()
        self.cluster = InMemoryKubernetesService()
        self.cluster.items = {
            "pod": [
                labeled("Pod", "web-1", "ns", app="web", tier="front"),
                labeled("Pod", "worker-1", "ns", app="worker"),
                labeled("Pod", "web-2", "other", app="web"),
            ],
            "node": [{"metadata": {"name": "node-1"}}],
        }

    def test_matches_selector(self):
        pod = labeled("Pod", "web-1", "ns", app="web", tier="front")
        self.assertTrue(matches_selector(pod, None))
        self.assertTrue(matches_selector(pod, "app=web, tier=front"))
        self.assertFalse(matches_selector(pod, "app=web,tier=back"))
        self.assertFalse(matches_selector({}, "app=web"))

    def test_find_resources(self):
        self.assertEqual(len(required(self.cluster.find_resources("pod", "ns"), "pods")), 2)
        self.assertEqual(len(required(self.cluster.find_resources("pod"), "pods")), 3, "every namespace")
        self.assertEqual(len(required(self.cluster.find_resources("node"), "nodes")), 1)
        self.assertIsNone(self.cluster.find_resources("ingress", "ns"), "a kind that is not a key cannot be listed")
        self.assertEqual(self.cluster.calls[:2], [("pod", "ns"), ("pod", None)])

    def test_list_and_get(self):
        self.assertEqual(
            [p["metadata"]["name"] for p in self.cluster.list_resources("pod", "ns", "app=web")], ["web-1"]
        )
        self.assertEqual(
            required(self.cluster.get_resource("pod", "web-2", "other"), "web-2")["metadata"]["name"], "web-2"
        )
        self.assertIsNone(self.cluster.get_resource("pod", "web-2", "ns"))

    def test_delete(self):
        self.assertTrue(self.cluster.delete_resource("pod", "worker-1", "ns"))
        self.assertTrue(self.cluster.delete_resource("pod", "worker-1", "ns"), "deleting twice is fine")
        self.assertTrue(self.cluster.delete_resources(["pod"], "ns", "app=web"))
        self.assertEqual(self.cluster.find_resources("pod", "ns"), [])
        self.assertEqual(
            len(required(self.cluster.find_resources("pod", "other"), "pods")), 1, "other namespaces are kept"
        )

    def test_apply_and_logs(self):
        self.cluster.apply_manifest("kind: Pod")
        self.assertEqual(self.cluster.manifests, ["kind: Pod"])
        self.assertEqual(self.cluster.get_pod_logs("ns", "app=web"), "")

    def test_not_ready(self):
        cluster = InMemoryKubernetesService(ready=False)
        cluster.items = self.cluster.items
        self.assertIsNone(cluster.find_resources("pod", "ns"))
        self.assertEqual(cluster.list_resources("pod", "ns"), [])
