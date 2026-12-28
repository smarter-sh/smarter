"""
The model of a Vectorstore, the resource that a Vectorstore manifest declares, and the choices of its fields.

A row holds the manifest's spec, the state of its database, and the progress of its last deploy.
"""

import re
from typing import Optional

from cache_results import cache_results
from django.db import models

from smarter.apps.backoffice.connection.models import ApiConnection
from smarter.apps.backoffice.provider.models import Provider
from smarter.apps.backoffice.vectorstore.enum import (
    SmarterVectorStoreBackends,
    VectorstoreHosting,
    VectorstoreMetric,
)
from smarter.apps.core.account.models import (
    MetaDataWithOwnershipModel,
    User,
)
from smarter.apps.core.secret.models import Secret
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType, required

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.VECTORSTORE_LOGGING])

PINECONE_INDEX_NAME_MAX_LENGTH = 45
"""The maximum length of a Pinecone index's name, which has only lowercase letters, digits and hyphens."""


class VectorstoreBackendKind(models.TextChoices):
    """The vector databases that Smarter supports, as the choices of :attr:`VectorstoreMeta.backend`."""

    QDRANT = SmarterVectorStoreBackends.QDRANT.value, "Qdrant"
    """Qdrant, self-hosted or in Qdrant Cloud."""

    PINECONE = SmarterVectorStoreBackends.PINECONE.value, "Pinecone"
    """Pinecone, a managed service."""


class VectorstoreHostingKind(models.TextChoices):
    """Who runs the vector database, as the choices of :attr:`VectorstoreMeta.hosting`."""

    SELF_HOSTED = VectorstoreHosting.SELF_HOSTED.value, "Self-hosted on Kubernetes"
    """Smarter runs it, on its Kubernetes cluster."""

    MANAGED = VectorstoreHosting.MANAGED.value, "Managed service"
    """A cloud service runs it."""


class VectorstoreMetricKind(models.TextChoices):
    """How the similarity of two vectors is measured, as the choices of :attr:`VectorstoreMeta.metric`."""

    COSINE = VectorstoreMetric.COSINE.value, "Cosine"
    """The cosine of the angle between the vectors."""

    EUCLIDEAN = VectorstoreMetric.EUCLIDEAN.value, "Euclidean"
    """The straight-line distance between the vectors."""

    DOTPRODUCT = VectorstoreMetric.DOTPRODUCT.value, "Dot product"
    """The dot product of the vectors."""


class VectorstoreStatus(models.TextChoices):
    """The lifecycle of a vectorstore's database."""

    PENDING = "pending", "Pending"
    """The manifest is applied, and the vectorstore has not been deployed."""

    PROVISIONING = "provisioning", "Provisioning"
    """It is being deployed: the database is being created, or is not reachable yet."""

    READY = "ready", "Ready"
    """The database is serving."""

    STOPPED = "stopped", "Stopped"
    """It was undeployed.

    A self-hosted database's data is kept on its volume.
    """

    FAILED = "failed", "Failed"
    """The deploy, or a later check, failed.

    ``status_message`` says why.
    """

    DELETING = "deleting", "Deleting"
    """The database is being destroyed."""


class VectorstoreMeta(MetaDataWithOwnershipModel):
    """
    A vector database, for retrieval-augmented generation (RAG).

    It is created by applying a Vectorstore manifest, whose spec is kept in :attr:`spec`.
    The fields that are queried or displayed are also columns. Its documents are
    :class:`~smarter.apps.backoffice.vectorstore.models.VectorstoreDocument`, and its dumps
    :class:`~smarter.apps.backoffice.vectorstore.models.VectorstoreSnapshot`.
    """

    # pylint: disable=C0115
    class Meta:
        verbose_name = "Vectorstore"
        verbose_name_plural = "Vectorstores"
        constraints = [
            models.UniqueConstraint(fields=["user_profile", "name"], name="vectorstore_vectorstoremeta_unique"),
        ]

    # --- the manifest ---------------------------------------------------------
    spec = models.JSONField(default=dict, blank=True, help_text="The manifest's spec, as it was applied.")
    backend = models.CharField(max_length=50, choices=VectorstoreBackendKind, help_text="The vector database product.")
    hosting = models.CharField(
        max_length=20,
        choices=VectorstoreHostingKind,
        default=VectorstoreHostingKind.MANAGED,
        help_text="self_hosted: Smarter runs it on Kubernetes. managed: a service such as Pinecone or Qdrant Cloud.",
    )
    connection = models.ForeignKey(
        ApiConnection,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="vector_databases",
        help_text="The ApiConnection of a managed database: its URL, and its API key Secret.",
    )
    is_active = models.BooleanField(default=True, help_text="Whether the vector database may be used.")
    dimension = models.PositiveIntegerField(default=1536, help_text="The number of dimensions of its vectors.")
    metric = models.CharField(max_length=20, choices=VectorstoreMetricKind, default=VectorstoreMetricKind.COSINE)
    deletion_protection = models.BooleanField(
        default=False, help_text="Refuse to destroy the database while it is enabled."
    )
    embeddings_provider = models.ForeignKey(
        Provider,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="vector_databases",
        help_text="The Provider whose embeddings model turns text into vectors.",
    )
    embeddings_model = models.CharField(max_length=255, blank=True, default="", help_text="e.g. text-embedding-3-small")

    # --- state ------------------------------------------------------------------
    status = models.CharField(max_length=20, choices=VectorstoreStatus, default=VectorstoreStatus.PENDING)
    status_message = models.TextField(blank=True, default="")
    index_name = models.CharField(
        max_length=255, blank=True, default="", help_text="The Pinecone index, or Qdrant collection, of the database."
    )
    endpoint_url = models.CharField(max_length=255, blank=True, default="", help_text="Where the database is reached.")
    api_key_secret = models.ForeignKey(
        Secret,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="vectorstores",
        help_text="The API key of a self-hosted database, generated by Smarter.",
    )
    deployment = models.JSONField(
        default=dict,
        blank=True,
        help_text=(
            "The progress of its last deploy: its conditions, attempts and last error. "
            "See smarter.apps.backoffice.vectorstore.deployment.VectorstoreDeploymentState."
        ),
    )
    vector_count = models.BigIntegerField(default=0, help_text="The number of vectors, as of last_checked_at.")
    stats = models.JSONField(default=dict, blank=True, help_text="The database's own statistics.")
    deployed_at = models.DateTimeField(null=True, blank=True)
    last_checked_at = models.DateTimeField(null=True, blank=True)
    last_snapshot_at = models.DateTimeField(null=True, blank=True)
    last_maintenance_at = models.DateTimeField(null=True, blank=True)

    @property
    def is_billable_resource(self) -> bool:
        """Whether the vectorstore is a resource that costs money.

        It always is.
        """
        return True

    @property
    def is_self_hosted(self) -> bool:
        """Whether Smarter runs the vectorstore's database, on Kubernetes."""
        return self.hosting == VectorstoreHostingKind.SELF_HOSTED

    @property
    def is_deployed(self) -> bool:
        """Whether the vectorstore is provisioning or ready."""
        return self.status in (VectorstoreStatus.PROVISIONING, VectorstoreStatus.READY)

    @property
    def maintenance(self) -> SmarterDictType:
        """The manifest's ``spec.maintenance``, or an empty dict."""
        spec = self.spec or {}
        maintenance = spec.get("maintenance") or {}
        return maintenance

    @property
    def kubernetes_name(self) -> str:
        """
        The name of a self-hosted database's Kubernetes resources, e.g. ``vectorstore-12``.

        It is derived from the primary key, rather than the name, so that a renamed vectorstore keeps its server.
        """
        return f"vectorstore-{self.pk}"

    def default_index_name(self) -> str:
        """
        Return the name of the index, or collection, that the manifest doesn't name.

        It is the vectorstore's name in lowercase letters, digits and hyphens. A Pinecone project or a Qdrant Cloud
        cluster may be shared by many accounts, so the name of a managed index ends with the account number.

        :returns: The name, at most :data:`PINECONE_INDEX_NAME_MAX_LENGTH` characters for Pinecone.
        """
        account_number = required(self.user_profile.account.account_number, f"vectorstore {self.name} account_number")
        account = re.sub(r"[^0-9]", "", account_number)
        name = re.sub(r"[^a-z0-9-]+", "-", str(self.name).lower()).strip("-")
        if self.backend == VectorstoreBackendKind.PINECONE:
            return f"{name[: PINECONE_INDEX_NAME_MAX_LENGTH - len(account) - 1]}-{account}".strip("-")
        if self.is_self_hosted:
            return name
        return f"{name}-{account}"

    @classmethod
    def get_cached_object(cls, *args, backend: Optional[str] = None, **kwargs) -> "VectorstoreMeta":
        """
        Return a cached vectorstore, by its name and backend, or by the arguments of the parent class's method.

        :param args: The parent method's arguments.
        :param backend: The vectorstore's backend. With ``name``, it selects the lookup by name and backend.
        :param kwargs: The parent method's keyword arguments, e.g. ``pk``, ``name`` and ``invalidate``, which reads the
            vectorstore again.
        :returns: The vectorstore.
        :raises VectorstoreMeta.DoesNotExist: If there is no such vectorstore.
        :raises VectorstoreMeta.MultipleObjectsReturned: If several users have a vectorstore with that name and backend.
        """

        @cache_results(cls.cache_expiration)
        def _get_object_by_name_and_backend(name: str, backend: str) -> "VectorstoreMeta":
            return (
                cls.objects.prefetch_related("tags")
                .select_related("user_profile", "user_profile__account", "user_profile__user")
                .get(name=name, backend=backend)
            )

        invalidate = kwargs.get("invalidate", False)
        name = kwargs.get("name")
        if name is not None and backend is not None:
            if invalidate:
                _get_object_by_name_and_backend.invalidate(name=name, backend=backend)
            return _get_object_by_name_and_backend(name=name, backend=backend)
        return super().get_cached_object(*args, **kwargs)  # type: ignore

    @classmethod
    def get_cached_vectorstores_for_user(cls, user: User, invalidate: bool = False) -> list["VectorstoreMeta"]:
        """
        Return the vectorstores that a user may read, cached by the user's id.

        :param user: The user, or None.
        :param invalidate: Invalidate the cached list first.
        :returns: The vectorstores, cached by user id, or an empty list for no user.
        """
        if user is None:
            return []

        # pylint: disable=unused-argument
        @cache_results()
        def get_cached_vectorstores_for_user_id(
            user_id: int,
        ) -> list["VectorstoreMeta"]:
            return list(VectorstoreMeta.objects.with_read_permission_for(user))

        if invalidate:
            get_cached_vectorstores_for_user_id.invalidate(user_id=user.id)  # type: ignore
        logger.debug("for %s", user)
        return get_cached_vectorstores_for_user_id(user_id=user.id)  # type: ignore

    def __str__(self) -> str:
        """
        Return the vectorstore's name, backend and hosting.

        :returns: For example, ``manuals (qdrant, self_hosted)``.
        """
        return f"{self.name} ({self.backend}, {self.hosting})"


__all__ = [
    "VectorstoreMeta",
    "VectorstoreBackendKind",
    "VectorstoreHostingKind",
    "VectorstoreMetricKind",
    "VectorstoreStatus",
]
