"""
The enumerations of the values of a Vectorstore manifest, and of the status messages of queued changes.

The manifest's models, the ORM model's choices and the backends all take their values from here.
"""

from smarter.common.enum import SmarterEnumAbstract
from smarter.common.exceptions import SmarterValueError


class SmarterVectorStoreBackends(SmarterEnumAbstract):
    """
    The vector databases that Smarter supports, the values of the manifest's ``spec.backend``.

    Each has an implementation in :data:`smarter.apps.backoffice.vectorstore.backends.BACKENDS`.
    """

    QDRANT = "qdrant"
    """`Qdrant <https://qdrant.tech/>`__, self-hosted on Kubernetes, or in Qdrant Cloud."""

    PINECONE = "pinecone"
    """`Pinecone <https://www.pinecone.io/>`__, a managed service."""

    @classmethod
    def str_to_backend(cls, backend_str: str) -> "SmarterVectorStoreBackends":
        """
        Return the backend whose value is a string, ignoring case.

        :param backend_str: The value, e.g. ``qdrant``, as text or UTF-8 bytes.
        :returns: The backend.
        :raises SmarterValueError: If no backend has that value.
        """
        if isinstance(backend_str, bytes):
            backend_str = backend_str.decode("utf-8")

        # Try case-insensitive key lookup
        for _, member in cls.__members__.items():
            if member.value.lower() == backend_str.lower():
                return member

        raise SmarterValueError(f"Invalid SmarterVectorStoreBackends value: {backend_str}.")


class VectorstoreHosting(SmarterEnumAbstract):
    """Who runs a vector database, the values of the manifest's ``spec.hosting``."""

    SELF_HOSTED = "self_hosted"
    """Smarter runs the database, on its Kubernetes cluster.

    Only Qdrant can be self-hosted.
    """

    MANAGED = "managed"
    """A cloud service, e.g. Pinecone or Qdrant Cloud, which Smarter reaches through an ApiConnection."""


class VectorstoreMetric(SmarterEnumAbstract):
    """How the similarity of two vectors is measured, the values of the manifest's ``spec.index.metric``."""

    COSINE = "cosine"
    """The cosine of the angle between the vectors, regardless of their lengths."""

    EUCLIDEAN = "euclidean"
    """The straight-line distance between the vectors."""

    DOTPRODUCT = "dotproduct"
    """The dot product of the vectors, which depends on their lengths as well as the angle between them."""


class VectorstoreQueuedMessage(SmarterEnumAbstract):
    """
    The status message of a vectorstore whose change is queued for the infrastructure worker.

    The web server checks a change, records one of these as the vectorstore's status message, and queues the task that
    makes it, with a function of :mod:`smarter.apps.backoffice.vectorstore.tasks.queue`. The task's own message, or its
    failure, replaces it.
    """

    PROVISION = "Provisioning queued."
    """The ``provision_vectorstore`` task, which applies the changes to a self-hosted server, is queued."""

    UNDEPLOY = "Undeploy queued."
    """The ``undeploy_vectorstore`` task is queued."""

    DELETE = "Delete queued."
    """The ``delete_vectorstore`` task is queued."""


__all__ = ["SmarterVectorStoreBackends", "VectorstoreHosting", "VectorstoreMetric", "VectorstoreQueuedMessage"]
