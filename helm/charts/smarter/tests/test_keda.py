"""
Tests of the Celery workers' KEDA autoscaling, keda in values.yaml (issue #1097).

With keda.enabled, each worker scales on the length of its own queue and on CPU, with a KEDA ScaledObject that
owns its HorizontalPodAutoscaler. These tests check that it is off by default, and changes nothing then; that
enabled, each worker gets a ScaledObject for its own queue, the worker's CPU-only HPA is left out, and the
workers' Deployments leave their replicas to KEDA; that KEDA authenticates as its own Redis user, from its own
Secret; that the Redis user may touch only the queues; and that the deploy action turns it on.

They render the chart with helm. Run them from the repository's root:

    python -m unittest discover -s helm/charts/smarter/tests
"""

import re
import unittest

from chart_render import (
    APP_NAME,
    CHART_PATH,
    NAMESPACE,
    documents_of_kind,
    needs_helm,
    render,
    workloads,
)

VALUES_PATH = CHART_PATH / "values.yaml"
ACTION_PATH = CHART_PATH.parent.parent.parent / ".github" / "actions" / "deploy" / "action.yml"
WORKFLOW_PATH = CHART_PATH.parent.parent.parent / ".github" / "workflows" / "deploy.yml"

QUEUES = {
    f"{APP_NAME}-worker": "default_celery_task_queue",
    f"{APP_NAME}-worker-infrastructure": "infrastructure_celery_task_queue",
    f"{APP_NAME}-worker-tools": "tools_celery_task_queue",
    f"{APP_NAME}-worker-extensions": "extensions_celery_task_queue",
}
"""Each worker's Deployment, and the queue that it takes its tasks from."""

REDIS_ADDRESS = f"smarter-redis-master.{NAMESPACE}.svc.cluster.local:6379"


def deployment_spec(document: str) -> str:
    """A rendered Deployment's own spec, before its pod template."""
    return document.split("\n  template:\n", 1)[0]


@needs_helm
class TestKedaDisabled(unittest.TestCase):
    """Off by default, the chart renders no KEDA object, and the workers keep their replicas and the CPU HPA."""

    @classmethod
    def setUpClass(cls):
        cls.documents = render({"workerTools": {"enabled": True}})

    def test_no_keda_objects(self):
        """No ScaledObject or TriggerAuthentication."""
        self.assertEqual(documents_of_kind(self.documents, "ScaledObject", "TriggerAuthentication"), {})

    def test_worker_hpa_and_replicas(self):
        """Hpa-worker.yaml scales the worker on CPU, and every worker's Deployment sets its replicas."""
        self.assertIn(f"{APP_NAME}-worker", documents_of_kind(self.documents, "HorizontalPodAutoscaler"))
        deployments = workloads(self.documents)
        for name in QUEUES:
            with self.subTest(worker=name):
                self.assertRegex(deployment_spec(deployments[name]), r"\n  replicas: \d+")


@needs_helm
class TestKeda(unittest.TestCase):
    """Enabled, each worker scales on its own queue's length and on CPU, as KEDA's own Redis user."""

    @classmethod
    def setUpClass(cls):
        cls.documents = render({"keda": {"enabled": True}, "workerTools": {"enabled": True}})
        cls.scaled_objects = documents_of_kind(cls.documents, "ScaledObject")
        cls.authentications = documents_of_kind(cls.documents, "TriggerAuthentication")

    def test_a_scaled_object_per_worker(self):
        """Each worker's ScaledObject targets its Deployment, and reads its own queue's length."""
        self.assertEqual(set(self.scaled_objects), set(QUEUES))
        for name, queue in QUEUES.items():
            with self.subTest(worker=name):
                document = self.scaled_objects[name]
                self.assertIn(f'scaleTargetRef:\n    name: "{name}"', document)
                self.assertIn("- type: redis", document)
                self.assertIn(f'listName: "{queue}"', document)
                self.assertIn(f'address: "{REDIS_ADDRESS}"', document)
                self.assertIn('databaseIndex: "0"', document)
                self.assertIn("- type: cpu", document)
                self.assertIn(f'name: "{APP_NAME}-redis-keda"', document)

    def test_never_to_zero(self):
        """Every worker keeps at least one replica: Beat's entries and the tool calls need one ready."""
        for name, document in self.scaled_objects.items():
            with self.subTest(worker=name):
                minimum = re.search(r"minReplicaCount: (\d+)", document)
                maximum = re.search(r"maxReplicaCount: (\d+)", document)
                assert minimum is not None and maximum is not None
                self.assertGreaterEqual(int(minimum.group(1)), 1)
                self.assertGreaterEqual(int(maximum.group(1)), int(minimum.group(1)))

    def test_keda_owns_the_hpa(self):
        """The worker's CPU-only HPA is left out, and KEDA names its own, keda-hpa-<name>."""
        self.assertNotIn(f"{APP_NAME}-worker", documents_of_kind(self.documents, "HorizontalPodAutoscaler"))
        self.assertIn(f"{APP_NAME}-api", documents_of_kind(self.documents, "HorizontalPodAutoscaler"))
        for document in self.scaled_objects.values():
            config = document.split("horizontalPodAutoscalerConfig:", 1)[1].split("triggers:", 1)[0]
            self.assertNotRegex(config, r"\n      name:")

    def test_deployments_leave_their_replicas_to_keda(self):
        """A Deployment that set replicas would reset KEDA's count on every upgrade."""
        deployments = workloads(self.documents)
        for name in QUEUES:
            with self.subTest(worker=name):
                self.assertNotRegex(deployment_spec(deployments[name]), r"\n  replicas:")

    def test_authenticates_from_its_own_secret(self):
        """The username and password come from smarter-redis-keda, the only Secret that KEDA's operator may read."""
        document = self.authentications[f"{APP_NAME}-redis-keda"]
        for parameter in ("username", "password"):
            self.assertRegex(document, rf"- parameter: {parameter}\n\s+name: smarter-redis-keda\n\s+key: {parameter}")
        self.assertNotIn("smarter-redis-users", document)
        self.assertNotIn("smarter-redis-password", document)


@needs_helm
class TestKedaWithoutToolWorkers(unittest.TestCase):
    """Without workerTools, only the two platform workers get a ScaledObject."""

    def test_two_scaled_objects(self):
        """Smarter-worker and smarter-worker-infrastructure."""
        documents = render({"keda": {"enabled": True}})
        self.assertEqual(
            set(documents_of_kind(documents, "ScaledObject")),
            {f"{APP_NAME}-worker", f"{APP_NAME}-worker-infrastructure"},
        )


class TestKedaRedisUser(unittest.TestCase):
    """The Redis user keda may run LLEN on the four queues, and nothing that reads or changes a message."""

    @classmethod
    def setUpClass(cls):
        text = VALUES_PATH.read_text(encoding="utf-8")
        match = re.search(r'"user keda on >\$\(< /opt/bitnami/redis/users/keda\) ([^"]+)"', text)
        if match is None:
            raise AssertionError("values.yaml's redis.master.preExecCmds don't define the user keda")
        cls.rules = match.group(1).split()

    def test_only_the_queues(self):
        """Its keys are the four queues, by their exact names."""
        keys = sorted(rule for rule in self.rules if rule.startswith("~") or rule.startswith("%"))
        self.assertEqual(keys, sorted(f"~{queue}" for queue in QUEUES.values()))

    def test_only_llen_and_connecting(self):
        """Every command is removed, then LLEN, TYPE, EVAL (KEDA's scaler is a script) and connecting are added back."""
        self.assertEqual(self.rules[len(QUEUES)], "-@all")
        added = {rule for rule in self.rules if rule.startswith("+")}
        self.assertEqual(
            added, {"+llen", "+type", "+eval", "+ping", "+hello", "+select", "+client|setinfo", "+client|setname"}
        )
        self.assertFalse([rule for rule in self.rules if rule.startswith("&")], "no pub/sub channel")


class TestKedaDeployAction(unittest.TestCase):
    """The deploy action turns KEDA on from its input, which the deploy workflow reads from a repository variable."""

    def test_action_sets_the_value(self):
        """Keda.enabled follows keda-enabled, which is off by default."""
        action = ACTION_PATH.read_text(encoding="utf-8")
        self.assertIn("--set keda.enabled=${{ inputs.keda-enabled == 'true' }}", action)
        match = re.search(r"\n  keda-enabled:\n(?:    .*\n)+", action)
        assert match is not None
        self.assertIn('default: "false"', match.group(0))

    def test_workflow_reads_the_variable(self):
        """The deploy workflow turns KEDA on, from its env KEDA_ENABLED."""
        workflow = WORKFLOW_PATH.read_text(encoding="utf-8")
        self.assertIn("keda-enabled: ${{ env.KEDA_ENABLED }}", workflow)
        self.assertIn('\n  KEDA_ENABLED: "true"\n', workflow)


if __name__ == "__main__":
    unittest.main()
