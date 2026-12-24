"""
Base classes and fakes of the vectorstore app's tests.

Nothing reaches a real cluster or service:

- :class:`FakeKubernetes` replaces the Kubernetes service, with :func:`configure_kubernetes`. The
  smarter-api container's kubeconfig is a real cluster's, so a self-hosted vectorstore must never
  be deployed without it.
- No Celery task is queued: :class:`TestVectorstoreQueuedTasksMixin` records every task that
  :mod:`smarter.apps.backoffice.vectorstore.tasks.queue` queues, for the whole test class, and
  :meth:`VectorstoreTestBase.deploy_now` runs the deploy's checks in the test instead. A queued task would
  run in a worker, which has neither the fake cluster nor the in-memory database. The ``.delay`` of the
  tasks that tests check most are also attributes: ``deploy_task``, ``load_task``, ``delete_task``,
  ``provision_task``, ``undeploy_task`` and ``delete_vectorstore_task``.
- The Qdrant backend uses an in-memory QdrantClient, which supports everything but snapshots.
- Embeddings are LangChain's deterministic fake.
"""

import os
from typing import Optional
from unittest.mock import MagicMock

import yaml
from langchain_core.embeddings import DeterministicFakeEmbedding
from qdrant_client import QdrantClient

from smarter.apps.backoffice.connection.models import ApiConnection
from smarter.apps.backoffice.provider.models import Provider
from smarter.apps.backoffice.vectorstore.backends import QdrantBackend
from smarter.apps.backoffice.vectorstore.deployment import VectorstoreDeploymentState
from smarter.apps.backoffice.vectorstore.kubernetes import (
    QdrantKubernetes,
    configure_kubernetes,
)
from smarter.apps.backoffice.vectorstore.models import VectorstoreMeta
from smarter.apps.backoffice.vectorstore.service import VectorstoreService
from smarter.apps.backoffice.vectorstore.tasks import queue
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.apps.core.secret.models import Secret
from smarter.lib.typing import SmarterDictType
from smarter.lib.unittest.base_classes import SmarterTestBase
from smarter.lib.unittest.queued_tasks import QueuedTasksPatcher, queued_calls

HERE = os.path.abspath(os.path.dirname(__file__))
DATA_PATH = os.path.join(HERE, "data")

DIMENSION = 32


def get_test_data(filename: str) -> SmarterDictType:
    with open(os.path.join(DATA_PATH, filename), encoding="utf-8") as f:
        return yaml.safe_load(f)


class FakeKubernetes:
    """A Kubernetes service that records what it is asked to do."""

    def __init__(self):
        self.reset()

    def reset(self):
        """Forget what was asked, and be ready again."""
        self.ready = True
        self.applied: list[str] = []
        self.deleted: list[tuple[list[str], str]] = []
        self.statefulset: Optional[SmarterDictType] = {"status": {"readyReplicas": 1}}
        self.volume_claim: Optional[SmarterDictType] = {"status": {"phase": "Bound"}}
        self.pods: list[SmarterDictType] = []
        self.fail_apply: Optional[str] = None

    def apply_manifest(self, manifest: str):
        if self.fail_apply:
            raise RuntimeError(self.fail_apply)
        self.applied.append(manifest)

    def get_resource(self, kind: str, name: str, namespace: str) -> Optional[SmarterDictType]:
        if kind == "persistentvolumeclaim":
            return self.volume_claim
        return self.statefulset

    def list_resources(self, kind: str, namespace: str, selector: Optional[str] = None) -> list[SmarterDictType]:
        return self.pods

    def delete_resources(self, kinds: list[str], namespace: str, selector: str) -> bool:
        self.deleted.append((kinds, selector))
        return True

    def get_pod_logs(self, namespace: str, selector: str, container=None, tail: int = 200) -> str:
        return f"logs of {selector}"


class TestVectorstoreQueuedTasksMixin(SmarterTestBase):
    """
    Keep every vectorstore task from reaching a worker, for a whole test class (ADR-030, rule 10).

    It patches ``delay`` and ``apply_async`` on every task that :mod:`smarter.apps.backoffice.vectorstore.tasks.queue` holds,
    from ``setUpClass`` to ``tearDownClass``, with :class:`~smarter.lib.unittest.queued_tasks.QueuedTasksPatcher`.
    :attr:`vectorstore_tasks` holds a stand-in for each task, by its function's name, which :meth:`setUp` resets.

    List it last among a test class's bases, so that it comes just before :class:`SmarterTestBase`. A test must not
    stop every patch (``patch.stopall``), which would stop these too: stop its own patchers.
    """

    vectorstore_tasks: dict[str, MagicMock]
    _vectorstore_tasks_patcher: QueuedTasksPatcher

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._vectorstore_tasks_patcher = QueuedTasksPatcher(queue)
        cls.vectorstore_tasks = cls._vectorstore_tasks_patcher.start()

    @classmethod
    def tearDownClass(cls):
        try:
            super().tearDownClass()
        finally:
            cls._vectorstore_tasks_patcher.stop()

    def setUp(self):
        """Forget the calls that the class's fixtures, or an earlier test, queued."""
        super().setUp()
        self.forget_vectorstore_tasks()

    def forget_vectorstore_tasks(self) -> None:
        """Forget every call recorded so far, e.g. those that a test's own fixture queued, before what it tests."""
        self._vectorstore_tasks_patcher.forget()

    def vectorstore_calls(self, name: str) -> list[SmarterDictType]:
        """
        Return the keyword arguments of each time a task was queued, whether with ``delay`` or ``apply_async``.

        :param name: The task's function's name, e.g. ``deploy_vectorstore``.
        :returns: The arguments of each call, in order.
        """
        calls = queued_calls(self.vectorstore_tasks[name])
        return calls


class VectorstoreTestBase(TestAccountMixin, TestVectorstoreQueuedTasksMixin):
    """Fixtures of the vectorstore app's tests: a Provider, an ApiConnection, and a fake cluster."""

    kubernetes: FakeKubernetes
    deploy_task: MagicMock
    load_task: MagicMock
    delete_task: MagicMock
    provision_task: MagicMock
    undeploy_task: MagicMock
    delete_vectorstore_task: MagicMock
    provider: Provider
    secret: Secret
    connection: ApiConnection

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.kubernetes = FakeKubernetes()
        # FakeKubernetes duck-types the KubernetesService methods that QdrantKubernetes calls.
        configure_kubernetes(lambda: cls.kubernetes)  # type: ignore[arg-type,return-value]
        cls.provider = Provider.objects.create(
            name=f"test_vs_provider_{cls.hash_suffix}",
            user_profile=cls.user_profile,
            base_url="https://api.example.com/v1/",
        )
        cls.secret = Secret.objects.create(
            name=f"test_vs_api_key_{cls.hash_suffix}",
            user_profile=cls.user_profile,
            encrypted_value=Secret.encrypt("test-api-key"),
        )
        cls.connection = ApiConnection.objects.create(
            name=f"test_vs_connection_{cls.hash_suffix}",
            user_profile=cls.user_profile,
            kind=SAMKinds.API_CONNECTION.value,
            base_url="https://qdrant.example.com:6333",
            api_key=cls.secret,
            auth_method="token",
        )

    @classmethod
    def tearDownClass(cls):
        try:
            configure_kubernetes(None)
            VectorstoreMeta.objects.filter(user_profile__account=cls.account).delete()
            Secret.objects.filter(user_profile__account=cls.account, name__startswith="vectorstore_").delete()
            cls.connection.delete()
            cls.secret.delete()
            cls.provider.delete()
        finally:
            super().tearDownClass()

    def setUp(self):
        super().setUp()
        self.kubernetes.reset()
        self.deploy_task = self.vectorstore_tasks["deploy_vectorstore"].delay
        self.load_task = self.vectorstore_tasks["load_vectorstore_document"].delay
        self.delete_task = self.vectorstore_tasks["delete_vectorstore_document"].delay
        self.provision_task = self.vectorstore_tasks["provision_vectorstore"].delay
        self.undeploy_task = self.vectorstore_tasks["undeploy_vectorstore"].delay
        self.delete_vectorstore_task = self.vectorstore_tasks["delete_vectorstore"].delay

    def spec(self, **overrides) -> SmarterDictType:
        """A self-hosted Qdrant spec, with overrides."""
        spec: SmarterDictType = {
            "backend": "qdrant",
            "hosting": "self_hosted",
            "isActive": True,
            "index": {"dimension": DIMENSION, "metric": "cosine", "deletionProtection": False},
            "embeddings": {
                "provider": self.provider.name,
                "model": "test-embedding",
                "chunkSize": 200,
                "chunkOverlap": 20,
            },
            "selfHosted": {"storage": "1Gi", "cpu": "100m", "memory": "256Mi"},
            "maintenance": {"snapshots": True, "snapshotIntervalHours": 24, "snapshotRetention": 2},
        }
        spec.update(overrides)
        return spec

    def new_vectorstore(self, name: str, user_profile=None, **spec_overrides) -> VectorstoreMeta:
        """A Vectorstore, as if its manifest were applied.

        It is deleted after the test.
        """
        spec = self.spec(**spec_overrides)
        vectorstore = VectorstoreMeta.objects.create(
            sharing="shared",
            name=f"{name}_{self.hash_suffix}",
            user_profile=user_profile or self.user_profile,
            spec=spec,
            backend=spec["backend"],
            hosting=spec["hosting"],
            connection=self.connection if spec["hosting"] == "managed" else None,
            dimension=spec["index"]["dimension"],
            metric=spec["index"]["metric"],
            deletion_protection=spec["index"].get("deletionProtection", False),
            embeddings_provider=self.provider,
            embeddings_model=spec["embeddings"]["model"],
        )
        self.addCleanup(VectorstoreMeta.objects.filter(pk=vectorstore.pk).delete)
        return vectorstore

    def service(self, vectorstore: VectorstoreMeta, client: Optional[QdrantClient] = None) -> VectorstoreService:
        """A service with an in-memory Qdrant client, the fake cluster, and fake embeddings."""
        backend = QdrantBackend(
            vectorstore,
            client=client or QdrantClient(location=":memory:"),
            kubernetes=QdrantKubernetes(vectorstore, kubernetes=self.kubernetes),  # type: ignore[arg-type]
        )
        return VectorstoreService(vectorstore, backend=backend, embeddings=DeterministicFakeEmbedding(size=DIMENSION))

    @staticmethod
    def deploy_now(service: VectorstoreService, max_checks: int = 1) -> VectorstoreDeploymentState:
        """
        Deploy, and make the deploy task's checks in the test, until the deploy ends or ``max_checks``.

        :returns: The deploy's state.
        """
        state = queue.queue_deploy_vectorstore(service)
        for _ in range(max_checks):
            if service.deployment_step(state.id) is None:
                break
        return service.deployment

    def ready_service(self, name: str, **spec_overrides) -> VectorstoreService:
        """A deployed, ready, vectorstore's service."""
        service = self.service(self.new_vectorstore(name, **spec_overrides))
        self.deploy_now(service)
        self.assertEqual(service.vectorstore.status, "ready", service.vectorstore.status_message)
        return service

    @staticmethod
    def mock_snapshots(service: VectorstoreService) -> MagicMock:
        """Replace the backend's snapshot methods, which in-memory Qdrant does not support."""
        # pylint: disable=import-outside-toplevel
        from smarter.apps.backoffice.vectorstore.backends import SnapshotInfo

        backend = MagicMock(wraps=service.backend)
        counter = {"n": 0}

        def create_snapshot(name):
            counter["n"] += 1
            return SnapshotInfo(name=f"{name}-{counter['n']}", size_bytes=1024)

        backend.create_snapshot.side_effect = create_snapshot
        backend.delete_snapshot.return_value = None
        backend.restore_snapshot.return_value = None
        service._backend = backend  # pylint: disable=protected-access
        return backend
