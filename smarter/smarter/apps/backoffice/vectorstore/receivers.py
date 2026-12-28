# pylint: disable=unused-argument
"""
The receivers of the vectorstore app's signals, which invalidate its caches and log its events.

Saving or deleting a vectorstore invalidates its owner's cached vectorstores, and saving or deleting any resource that
the Vectorstore list shows invalidates the list's cached pages. The receivers of
:mod:`smarter.apps.backoffice.vectorstore.signals` write each event to the log.
"""

from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver
from smarter_types import SAMKinds

from smarter.lib import logging
from smarter.lib.django.listview_cache import connect_listview_cache
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .models import VectorstoreMeta
from .signals import (
    document_load_failed,
    document_loaded,
    vectorstore_deployed,
    vectorstore_destroyed,
    vectorstore_status_changed,
)

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.RECEIVER_LOGGING, SmarterWaffleSwitches.VECTORSTORE_LOGGING]
)


@receiver(post_save, sender=VectorstoreMeta)
@receiver(post_delete, sender=VectorstoreMeta)
def vectorstore_changed(sender, instance: VectorstoreMeta, **kwargs):
    """
    Invalidate the cached vectorstore, and its owner's cached querysets, when it is saved or deleted.

    :param sender: The model class.
    :param instance: The vectorstore.
    :param kwargs: The signal's other arguments. Not used.
    """
    # pylint: disable=import-outside-toplevel
    from .caching import invalidate_all_cached_vectorstores_for_user_profile

    try:
        # invalidating re-reads it, which a deleted vectorstore cannot be.
        VectorstoreMeta.get_cached_object(invalidate=True, pk=instance.pk)
    except VectorstoreMeta.DoesNotExist:
        pass
    if instance.user_profile_id:  # type: ignore[attr-defined]
        invalidate_all_cached_vectorstores_for_user_profile(instance.user_profile)


@receiver(vectorstore_deployed)
def vectorstore_deployed_receiver(sender, vectorstore: VectorstoreMeta, **kwargs):
    """
    Log that a vectorstore's infrastructure was created.

    :param sender: The sender's class.
    :param vectorstore: The vectorstore.
    :param kwargs: The signal's other arguments. Not used.
    """
    logger.info("Vectorstore %s deployed.", vectorstore)


@receiver(vectorstore_destroyed)
def vectorstore_destroyed_receiver(sender, vectorstore: VectorstoreMeta, **kwargs):
    """
    Log that a vectorstore's database was destroyed.

    :param sender: The sender's class.
    :param vectorstore: The vectorstore.
    :param kwargs: The signal's other arguments. Not used.
    """
    logger.info("Vectorstore %s destroyed.", vectorstore)


@receiver(vectorstore_status_changed)
def vectorstore_status_changed_receiver(sender, vectorstore: VectorstoreMeta, previous, status, message, **kwargs):
    """
    Log a vectorstore's change of status, as a warning if the vectorstore failed.

    :param sender: The sender's class.
    :param vectorstore: The vectorstore.
    :param previous: Its previous status.
    :param status: Its new status.
    :param message: The reason, or an empty string.
    :param kwargs: The signal's other arguments. Not used.
    """
    log = logger.warning if status == "failed" else logger.info
    # not the message, which may quote the database's error: it is on the vectorstore.
    log("Vectorstore %s: %s -> %s", vectorstore, previous, status)


@receiver(document_loaded)
def document_loaded_receiver(sender, document, **kwargs):
    """
    Log that a document was loaded, and its number of chunks.

    :param sender: The sender's class.
    :param document: The document.
    :param kwargs: The signal's other arguments. Not used.
    """
    logger.info(
        "document %s of %s loaded, %s chunks.",
        document.pk,
        document.vectorstore,
        document.chunk_count,
    )


@receiver(document_load_failed)
def document_load_failed_receiver(sender, document, error, **kwargs):
    """
    Log a warning that a document could not be loaded.

    :param sender: The sender's class.
    :param document: The document.
    :param error: The error's message.
    :param kwargs: The signal's other arguments. Not used.
    """
    # neither its name, which may be a person's file or a signed url, nor the error, which may quote its text.
    logger.warning("document %s of %s failed to load.", document.pk, document.vectorstore)


# the list view's cached pages are stale when the resources that it shows change. See smarter.apps.core.account.api.web.listview.
connect_listview_cache(
    "Vectorstore",
    "vectorstore.VectorstoreMeta",
    "vectorstore.VectorstoreDocument",
    "vectorstore.VectorstoreSnapshot",
    "vectorsearch.Vectorsearch",
)
# the Secret list shows whether a Secret is in use, which depends on this app's resources.
connect_listview_cache(SAMKinds.SECRET.value, "vectorstore.VectorstoreMeta")
