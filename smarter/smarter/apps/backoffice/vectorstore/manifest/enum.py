"""The enumeration of the keys of a Vectorstore manifest's ``spec``."""

from smarter.common.enum import SmarterEnumAbstract


class SAMVectorstoreSpecKeys(SmarterEnumAbstract):
    """The keys of the ``spec`` of a Vectorstore manifest."""

    BACKEND = "backend"
    """The vector database, ``qdrant`` or ``pinecone``."""

    HOSTING = "hosting"
    """Who runs the database, ``self_hosted`` or ``managed``."""

    CONNECTION = "connection"
    """The name of a managed database's ApiConnection."""

    IS_ACTIVE = "isActive"
    """Whether the Vectorstore can be used."""

    INDEX = "index"
    """The settings of the index, or collection."""

    EMBEDDINGS = "embeddings"
    """The settings of the embeddings model, and of the chunks."""

    SELF_HOSTED = "selfHosted"
    """The resources of a self-hosted server."""

    PINECONE = "pinecone"
    """The cloud and region of a Pinecone index."""

    MAINTENANCE = "maintenance"
    """The schedule and retention of the snapshots."""


__all__ = ["SAMVectorstoreSpecKeys"]
