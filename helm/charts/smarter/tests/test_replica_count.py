"""
Tests of global.replicaCount, which sizes the platform's scalable Deployments, and api.replicaCount, which sizes the api alone.

The api, the Celery worker, the tool worker, the Extension worker and the egress proxy start with
global.replicaCount pods, the egress proxy never fewer than egressProxy.minReplicas (2, issue #1149), and their autoscalers, the api's and the worker's HorizontalPodAutoscalers or
the workers' KEDA ScaledObjects, never scale them below it. 1, the default, is the lite deployment; 3 is
the production one. Beat and the infrastructure worker keep one replica. These tests render the chart at
1 and at 3, and check every Deployment and autoscaler, the api's rolling update at 1, and that the deploy
action passes the setting on.

They render the chart with helm. Run them from the repository's root:

    python -m unittest discover -s helm/charts/smarter/tests
"""

import re
import unittest

from chart_render import (
    APP_NAME,
    CHART_PATH,
    documents_of_kind,
    needs_helm,
    render,
    workloads,
)

ACTION_PATH = CHART_PATH.parent.parent.parent / ".github" / "actions" / "deploy" / "action.yml"
WORKFLOW_PATH = CHART_PATH.parent.parent.parent / ".github" / "workflows" / "deploy.yml"

SCALED = (
    f"{APP_NAME}-api",
    f"{APP_NAME}-worker",
    f"{APP_NAME}-worker-tools",
    f"{APP_NAME}-worker-extensions",
    f"{APP_NAME}-egress-proxy",
)
"""The Deployments that global.replicaCount sizes."""

PROXY = f"{APP_NAME}-egress-proxy"
"""The egress proxy, which runs at least egressProxy.minReplicas pods."""

SINGLE = (f"{APP_NAME}-beat", f"{APP_NAME}-worker-infrastructure")
"""The Deployments that keep one replica, whatever global.replicaCount is."""

ENABLED = {"workerTools": {"enabled": True}, "egressProxy": {"enabled": True}}
"""The values that render every Deployment that global.replicaCount sizes."""


def replicas(document: str) -> int:
    """A rendered Deployment's spec.replicas."""
    spec = document.split("\n  template:\n", 1)[0]
    match = re.search(r"\n  replicas: (\d+)", spec)
    if match is None:
        raise AssertionError("the Deployment sets no replicas")
    return int(match.group(1))


def field(document: str, name: str) -> int:
    """An integer field of a rendered document, e.g. an autoscaler's minReplicas."""
    match = re.search(rf"\n  {name}: (\d+)", document)
    if match is None:
        raise AssertionError(f"the document has no {name}")
    return int(match.group(1))


def rolling_update(document: str) -> str:
    """A rendered Deployment's strategy.rollingUpdate block."""
    return document.split("\n  strategy:\n", 1)[1].split("\n    type: RollingUpdate", 1)[0]


@needs_helm
class TestLite(unittest.TestCase):
    """By default, one pod of each, and autoscalers whose minimum is one."""

    @classmethod
    def setUpClass(cls):
        cls.documents = render(ENABLED)
        cls.deployments = workloads(cls.documents)

    def test_one_replica_of_each(self):
        """Every scalable Deployment but the egress proxy, and Beat and the infrastructure worker, run one pod."""
        for name in SCALED + SINGLE:
            if name == PROXY:
                continue
            with self.subTest(deployment=name):
                self.assertEqual(replicas(self.deployments[name]), 1)

    def test_two_egress_proxies(self):
        """The egress proxy runs egressProxy.minReplicas, 2, pods: one would be a single point of failure (#1149)."""
        self.assertEqual(replicas(self.deployments[PROXY]), 2)

    def test_autoscalers_from_one(self):
        """The api's and the worker's HorizontalPodAutoscalers scale from one pod."""
        autoscalers = documents_of_kind(self.documents, "HorizontalPodAutoscaler")
        for name in (f"{APP_NAME}-api", f"{APP_NAME}-worker"):
            with self.subTest(autoscaler=name):
                self.assertEqual(field(autoscalers[name], "minReplicas"), 1)

    def test_the_only_api_pod_stays_up_during_a_deploy(self):
        """With one api pod, a deploy starts the new pod before it stops the old one."""
        strategy = rolling_update(self.deployments[f"{APP_NAME}-api"])
        self.assertIn("maxSurge: 1", strategy)
        self.assertIn("maxUnavailable: 0", strategy)


@needs_helm
class TestProduction(unittest.TestCase):
    """At 3, three pods of each scalable Deployment, and autoscalers whose minimum is three."""

    @classmethod
    def setUpClass(cls):
        cls.documents = render({**ENABLED, "global": {"replicaCount": 3}})
        cls.deployments = workloads(cls.documents)

    def test_three_replicas_of_each(self):
        """Every scalable Deployment runs three pods."""
        for name in SCALED:
            with self.subTest(deployment=name):
                self.assertEqual(replicas(self.deployments[name]), 3)

    def test_beat_and_the_infrastructure_worker_keep_one(self):
        """Two schedulers would send every scheduled task twice; the infrastructure worker runs alone."""
        for name in SINGLE:
            with self.subTest(deployment=name):
                self.assertEqual(replicas(self.deployments[name]), 1)

    def test_autoscalers_from_three(self):
        """The api's and the worker's HorizontalPodAutoscalers never go below three, and can go above."""
        autoscalers = documents_of_kind(self.documents, "HorizontalPodAutoscaler")
        for name in (f"{APP_NAME}-api", f"{APP_NAME}-worker"):
            with self.subTest(autoscaler=name):
                self.assertEqual(field(autoscalers[name], "minReplicas"), 3)
                self.assertGreater(field(autoscalers[name], "maxReplicas"), 3)

    def test_the_api_rolls_with_its_own_settings(self):
        """Above one pod, the api's rolling update is api.rollingUpdate's."""
        strategy = rolling_update(self.deployments[f"{APP_NAME}-api"])
        self.assertIn("maxUnavailable: 1", strategy)


@needs_helm
class TestApiAlone(unittest.TestCase):
    """Api.replicaCount sizes the api apart from the workers and the egress proxy."""

    @classmethod
    def setUpClass(cls):
        cls.documents = render({**ENABLED, "api": {"replicaCount": 2}})
        cls.deployments = workloads(cls.documents)

    def test_two_api_pods(self):
        """The api runs two pods, and its HorizontalPodAutoscaler never goes below two."""
        self.assertEqual(replicas(self.deployments[f"{APP_NAME}-api"]), 2)
        autoscalers = documents_of_kind(self.documents, "HorizontalPodAutoscaler")
        self.assertEqual(field(autoscalers[f"{APP_NAME}-api"], "minReplicas"), 2)

    def test_the_others_keep_global_replica_count(self):
        """The workers, and the worker's autoscaler, keep global.replicaCount, 1."""
        for name in SCALED:
            if name in (f"{APP_NAME}-api", PROXY):
                continue
            with self.subTest(deployment=name):
                self.assertEqual(replicas(self.deployments[name]), 1)
        autoscalers = documents_of_kind(self.documents, "HorizontalPodAutoscaler")
        self.assertEqual(field(autoscalers[f"{APP_NAME}-worker"], "minReplicas"), 1)

    def test_the_api_rolls_with_its_own_settings(self):
        """With two api pods, the api's rolling update is api.rollingUpdate's."""
        strategy = rolling_update(self.deployments[f"{APP_NAME}-api"])
        self.assertIn("maxUnavailable: 1", strategy)


@needs_helm
class TestApiOne(unittest.TestCase):
    """Api.replicaCount 1 keeps one api pod, and its safe rollout, under global.replicaCount 3."""

    @classmethod
    def setUpClass(cls):
        cls.documents = render({**ENABLED, "global": {"replicaCount": 3}, "api": {"replicaCount": 1}})
        cls.deployments = workloads(cls.documents)

    def test_one_api_pod_three_workers(self):
        """The api runs one pod, the worker three."""
        self.assertEqual(replicas(self.deployments[f"{APP_NAME}-api"]), 1)
        self.assertEqual(replicas(self.deployments[f"{APP_NAME}-worker"]), 3)

    def test_the_only_api_pod_stays_up_during_a_deploy(self):
        """With one api pod, a deploy starts the new pod before it stops the old one."""
        strategy = rolling_update(self.deployments[f"{APP_NAME}-api"])
        self.assertIn("maxSurge: 1", strategy)
        self.assertIn("maxUnavailable: 0", strategy)


@needs_helm
class TestProductionWithKeda(unittest.TestCase):
    """With KEDA, each worker's ScaledObject scales from three, except the infrastructure worker's."""

    @classmethod
    def setUpClass(cls):
        cls.documents = render({**ENABLED, "keda": {"enabled": True}, "global": {"replicaCount": 3}})
        cls.scaled_objects = documents_of_kind(cls.documents, "ScaledObject")

    def test_minimums(self):
        """The worker, the tool worker and the Extension worker scale from three; the infrastructure worker from one."""
        expected = {
            f"{APP_NAME}-worker": 3,
            f"{APP_NAME}-worker-tools": 3,
            f"{APP_NAME}-worker-extensions": 3,
            f"{APP_NAME}-worker-infrastructure": 1,
        }
        for name, minimum in expected.items():
            with self.subTest(worker=name):
                self.assertEqual(field(self.scaled_objects[name], "minReplicaCount"), minimum)


class TestDeployAction(unittest.TestCase):
    """The deploy workflow sets the replicas, and the deploy action passes them to the chart."""

    def test_the_action_sets_global_replica_count(self):
        """The action's replica-count input, 1 unless given, becomes global.replicaCount."""
        text = ACTION_PATH.read_text(encoding="utf-8")
        self.assertRegex(text, r'\n  replica-count:\n    description: "[^"]+"\n    required: false\n    default: "1"\n')
        self.assertIn("--set global.replicaCount=${{ inputs.replica-count }}", text)

    def test_the_workflow_passes_its_replica_count(self):
        """Deploy.yml's REPLICA_COUNT reaches the action."""
        text = WORKFLOW_PATH.read_text(encoding="utf-8")
        self.assertRegex(text, r'\n  REPLICA_COUNT: "\d+"\n')
        self.assertIn("replica-count: ${{ env.REPLICA_COUNT }}", text)

    def test_the_action_sets_api_replica_count(self):
        """The action's api-replica-count input, or replica-count when it is empty, becomes api.replicaCount."""
        text = ACTION_PATH.read_text(encoding="utf-8")
        self.assertRegex(
            text, r'\n  api-replica-count:\n    description: "[^"]+"\n    required: false\n    default: ""\n'
        )
        self.assertIn("--set api.replicaCount=${{ inputs.api-replica-count || inputs.replica-count }}", text)

    def test_the_workflow_passes_its_api_replica_count(self):
        """Deploy.yml's API_REPLICA_COUNT reaches the action."""
        text = WORKFLOW_PATH.read_text(encoding="utf-8")
        self.assertRegex(text, r'\n  API_REPLICA_COUNT: "\d*"\n')
        self.assertIn("api-replica-count: ${{ env.API_REPLICA_COUNT }}", text)


if __name__ == "__main__":
    unittest.main()
