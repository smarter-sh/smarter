"""
Test :mod:`smarter.apps.core.infrastructure.services.kubernetes`.

The real ``kubectl`` never runs: ``subprocess.run`` is replaced by :class:`FakeKubectl`, and the kubeconfig comes from
the in-memory provider.
"""

import os
import subprocess
import tempfile
from typing import Optional
from unittest.mock import patch

import yaml

from smarter.apps.core.infrastructure.exceptions import (
    InfrastructureConfigurationError,
    KubernetesServiceError,
)
from smarter.apps.core.infrastructure.models import InfrastructureResource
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
    """
    Return the result of a finished ``kubectl`` command, as ``subprocess.run()`` returns it.

    :param returncode: The exit code, which is 0 for success.
    :param stdout: The command's output.
    :param stderr: The command's error output.
    :returns: The result.
    """
    return subprocess.CompletedProcess(args=["kubectl"], returncode=returncode, stdout=stdout, stderr=stderr)


class FakeKubectl:
    """
    A replacement for ``subprocess.run()`` that simulates ``kubectl`` with a cluster in memory.

    The Kubernetes service works by running ``kubectl`` commands. An instance of this class receives each command
    instead, and supports the verbs that the service uses: ``apply``, ``get``, ``delete`` and ``logs``. ``apply`` only
    records its manifest, and creates no resource.

    **Attributes**

    - ``resources``: the resources that exist, by kind and name. Initially, only the namespace :data:`NAMESPACE`.
    - ``commands``: each command that was run, as a list of arguments.
    - ``applied``: each manifest that was applied.
    - ``fail``: an error message with which every command fails, or None.
    """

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
        Simulate ``kubectl get`` of several resources, given as kind/name, which returns a List.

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
        Simulate ``kubectl get`` of one resource by kind and name, or of every resource of a kind.

        :param args: The command's arguments, after ``kubectl``.
        :returns: The resource, or an empty output or an error if it does not exist, or all resources of the kind.
        """
        if args[-2:] == ["-o", "name"]:
            return self._get_names(args)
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

    def _get_names(self, args: list[str]) -> subprocess.CompletedProcess:
        """
        Simulate ``kubectl get -o name``, whatever the selector: list every resource of the comma-separated kinds.

        kubectl adds the API group to a kind outside the core group, e.g. ``statefulset.apps``.

        :param args: The command's arguments, after ``kubectl``.
        :returns: One resource per line.
        """
        kinds = args[1].split(",")
        lines = []
        for kind, name in self.resources:
            if kind in kinds:
                qualified_kind = "statefulset.apps" if kind == "statefulset" else kind
                lines.append(f"{qualified_kind}/{name}\n")
        return completed(stdout="".join(lines))

    def _delete(self, args: list[str]) -> subprocess.CompletedProcess:
        """
        Simulate ``kubectl delete``: remove the named resource of each of the comma-separated kinds.

        A deletion with a selector succeeds, but removes nothing.

        :param args: The command's arguments, after ``kubectl``.
        :returns: Success.
        """
        for kind in args[1].split(","):
            if len(args) > 2 and not args[2].startswith("-"):
                self.resources.pop((kind, args[2]), None)
        return completed()


class KubernetesTestBase(InfrastructureTestBase):
    """
    The base class of the tests of the Kubernetes service, which prevents ``kubectl`` from running.

    **What setUp() sets**

    - ``kubectl``: the :class:`FakeKubectl` that replaces ``subprocess.run()`` in the service's module.
    - ``settings``: the mock that replaces the settings there. The environment's namespace is :data:`NAMESPACE`.
    - ``kubernetes``: the service to test, with the in-memory provider. It is a
      :class:`~smarter.apps.core.infrastructure.services.kubernetes.KubectlKubernetesService`.

    A test adds resources to ``self.kubectl.resources``, calls a method of ``self.kubernetes``, and examines
    ``self.kubectl.commands``.
    """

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
    """
    Test when the platform considers its Kubernetes cluster ready, and what it reports otherwise.

    The cluster is ready if ``kubectl`` is configured and can read the environment's namespace. ``kubectl`` fails in the
    same way for a missing namespace, refused credentials and an unreachable cluster, so the service reads its error
    output to report the real cause. The connection is reported once, by a signal and in the log. The tests run against
    :class:`FakeKubectl`, with recorded error messages.
    """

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
        """Credentials that the cluster refuses are reported as such, and not as a missing namespace (#1105)."""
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
        """The reason is that ``kubectl`` is not configured, or is refused in unit tests, and no command runs."""
        self.provider.ready = False
        self.assertEqual(self.kubernetes.namespace_problem(NAMESPACE), "kubectl is not configured for the cluster")
        refused = KubectlKubernetesService()
        with patch(f"{MODULE}.in_cluster_server", return_value=None):
            problem = refused.namespace_problem(NAMESPACE)
        self.assertIn("unit tests", str(problem))
        self.assertEqual(self.kubectl.commands, [])

    def test_kubectl_namespace_problem(self):
        """The error output of ``kubectl`` determines the cause, and an unknown error lists every possible cause."""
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
        """The unit tests may not run ``kubectl`` unless allowed, because the containers' kubeconfig is real."""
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
    """
    Test how the platform applies, reads, lists and deletes the resources of its cluster.

    Resources that cost money, such as volumes and load balancers, send billable signals. A manifest is logged without
    the values of its Secrets. A rejected manifest raises an exception, but the other operations return an empty result
    if the cluster is not ready or refuses. A deletion of several resources requires a selector, so that it cannot
    delete everything. The tests run against :class:`FakeKubectl`.
    """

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
        """The volumes and load balancers in a manifest send the signals of billable resources."""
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
        """A cluster-scoped kind, e.g. a ClusterIssuer, is read and deleted without a namespace."""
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
        destroyed = [(e["resource_type"], e["resource_name"]) for e in self.sent(events, billable_resource_destroyed)]
        self.assertEqual(destroyed, [("kubernetes.persistentvolumeclaim", "models")])

    def test_delete_by_selector_closes_the_ledger_rows(self):
        """The rows that applying a manifest created are closed when a selector deletes its resources."""
        name = f"test-ledger-{self.hash_suffix}"
        rows = InfrastructureResource.objects.filter(resource_name=name)
        self.addCleanup(rows.delete)
        claim = {"kind": "PersistentVolumeClaim", "metadata": {"name": name}}
        statefulset = {"kind": "StatefulSet", "metadata": {"name": name}, "spec": {"volumeClaimTemplates": [claim]}}
        self.kubernetes.apply_manifest(yaml.safe_dump_all([claim, statefulset]))
        self.assertEqual(rows.filter(status=InfrastructureResource.Status.ACTIVE).count(), 2)

        self.kubectl.resources[("persistentvolumeclaim", name)] = claim
        self.kubectl.resources[("statefulset", name)] = statefulset
        kinds = ["statefulset", "service", "persistentvolumeclaim"]
        self.assertTrue(self.kubernetes.delete_resources(kinds, NAMESPACE, "a=b"))
        self.assertEqual(rows.count(), 2)
        self.assertEqual(rows.filter(status=InfrastructureResource.Status.DESTROYED).count(), 2)
        self.assertFalse(InfrastructureResource.objects.filter(resource_name="a=b").exists())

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
    """
    Test that ``kubectl`` authenticates with a token from the cloud provider.

    Creating a token takes time, so one is reused until it expires. Without one, ``kubectl`` uses its kubeconfig. The
    token is a credential, so it never appears in the log. The provider's token method is patched, and the commands are
    recorded by :class:`FakeKubectl`.
    """

    def test_without_a_token(self):
        """If the provider has no token, ``kubectl`` authenticates with its kubeconfig."""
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
        """The log of a failed ``kubectl`` command contains its arguments, but not the token."""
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
    """
    Test that ``kubectl`` authenticates as the pod's own ServiceAccount when the platform runs in a cluster.

    Kubernetes gives each pod a token and the address of its API server, so the cloud provider's credentials are not
    needed. Kubernetes replaces the token regularly, so it is read again for each command. ``setUp()`` simulates a pod:
    it writes a token to a temporary directory, which replaces the ServiceAccount's directory, and sets the variables
    that contain the API server's address.
    """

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
        """
        Write a token to the simulated ServiceAccount directory, as Kubernetes does when it replaces the token.

        :param token: The token.
        """
        with open(os.path.join(self.directory, "token"), "w", encoding="utf-8") as token_file:
            token_file.write(token + "\n")

    def test_in_cluster_server(self):
        self.assertEqual(in_cluster_server(), "https://10.0.0.1:443")
        with patch.dict(os.environ, {"KUBERNETES_SERVICE_HOST": "fd00::1"}):
            self.assertEqual(in_cluster_server(), "https://[fd00::1]:443")

    def test_not_in_cluster(self):
        """Outside a pod, or in a pod without a token, there is no in-cluster API server to use."""
        with patch.dict(os.environ, {}):
            os.environ.pop("KUBERNETES_SERVICE_HOST")
            self.assertIsNone(in_cluster_server())
        os.remove(os.path.join(self.directory, "token"))
        self.assertIsNone(in_cluster_server())

    def test_service_account(self):
        """The ServiceAccount's token is used, so the provider writes no kubeconfig and creates no token."""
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
        """A token that Kubernetes has replaced is used by the next command."""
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
    """
    Test the operations with which the deployment of an LLMClient publishes its host on the internet.

    A deployed host needs three resources: an Ingress, a TLS certificate and the Secret that contains it. The deployment
    verifies them, preferably with one ``kubectl`` command, and waits for cert-manager to issue the certificate. If it
    is not issued, the log contains the reason. The tests run against :class:`FakeKubectl`, to which :meth:`add_ingress`
    adds the resources.
    """

    def add_ingress(self, certificate_ready: str = "True"):
        """
        Add the Ingress, the Secret and the Certificate of the host ``app.example.com`` to the cluster.

        :param certificate_ready: The status of the certificate's ``Ready`` condition: ``"True"`` or ``"False"``.
        :returns: The host name.
        """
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
        """The Ingress, the Certificate and the Secret are read with a single ``kubectl`` command."""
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
        """If the single ``kubectl`` command fails, each resource is read separately."""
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
        """Empty output and invalid JSON contain no resource, and a single resource is accepted without a List."""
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
        """The log contains cert-manager's reason and message for a certificate that is not issued (#1336)."""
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
    """
    Test the method with which the inventory lists the resources of a kind, ``find_resources()``.

    The inventory records missing resources as destroyed, so it must distinguish a kind that has no resources, for which
    the result is an empty list, from one that could not be listed, for which it is None. This is the case if the
    cluster is not ready, ``kubectl`` fails, or its output is invalid. The tests run against :class:`FakeKubectl`.
    """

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
    """
    Test the functions that examine a manifest before it is applied.

    They find the resources that cost money, list the kinds for the log, and remove the values of Secrets before the
    manifest is logged. A manifest that is not valid YAML has no resources and no kinds, and is not logged. The
    functions need no cluster.
    """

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
    """
    Test the annotation that applies the platform's Traefik middlewares to a host.

    An Ingress names its middlewares in an annotation. The function names the redirect to HTTPS and the limits for each
    client, in the environment's namespace.
    """

    def test_names_every_middleware_in_the_namespace(self):
        """The HTTPS redirect precedes the two limits for each client, all named as Traefik requires."""
        self.assertEqual(
            traefik_router_middlewares("smarter-platform-test"),
            "smarter-platform-test-https-redirect@kubernetescrd,"
            "smarter-platform-test-ratelimit@kubernetescrd,"
            "smarter-platform-test-inflightreq@kubernetescrd",
        )


class TestConfigureKubernetes(InfrastructureTestBase):
    """
    Test which Kubernetes service the platform uses, and how a test replaces it.

    By default the service runs ``kubectl`` with the current cloud provider. It is created once, but created again if
    the provider changes. ``configure_kubernetes()`` installs another service, and ``configure_kubernetes(None)``
    restores the default.
    """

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
        """Install another in-memory provider as the platform's cloud provider."""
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
    """
    Return a resource with labels, in the format of ``kubectl get -o json``.

    :param kind: The kind, e.g. ``Pod``.
    :param name: The resource's name.
    :param namespace: Its namespace.
    :param labels: Its labels.
    :returns: The resource.
    """
    return {"kind": kind, "metadata": {"name": name, "namespace": namespace, "labels": labels}}


class TestInMemoryKubernetesService(InfrastructureTestBase):
    """
    Test the in-memory cluster with which other tests replace Kubernetes.

    It must behave like a real cluster: it selects resources by namespace and by label, deleting a missing resource
    succeeds, and a kind that is absent from ``items`` cannot be listed. ``setUp()`` creates a cluster with a node, and
    with pods in two namespaces.
    """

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
