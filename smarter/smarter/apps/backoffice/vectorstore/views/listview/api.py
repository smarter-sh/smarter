# pylint: disable=W0613
"""
The web console's API of the Vectorstore list: list, clone, rename and delete vectorstores.

:mod:`smarter.apps.backoffice.vectorstore.api.web.urls` mounts these views, and the list's React app calls them.
"""

from http import HTTPStatus

from django.db import models, transaction

from smarter.apps.backoffice.vectorstore.caching import (
    invalidate_all_cached_vectorstores_for_user_profile,
)
from smarter.apps.backoffice.vectorstore.models import (
    VectorstoreMeta,
    VectorstoreStatus,
)
from smarter.apps.backoffice.vectorstore.serializers import VectorstoreSerializer
from smarter.apps.backoffice.vectorstore.service import (
    VectorstoreService,
    VectorstoreServiceError,
)
from smarter.apps.backoffice.vectorstore.tasks import queue
from smarter.apps.core.account.api.web.listview import SmarterListApiView
from smarter.apps.core.account.api.web.listview.actions import (
    SmarterListActionRefusedError,
    SmarterListApiActionView,
    SmarterListApiCloneView,
    SmarterListApiDeleteView,
    SmarterListApiRenameView,
)
from smarter.apps.core.account.models import UserProfile
from smarter.apps.core.platform.pagination import DEFAULT_SORT_FIELDS
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType

STATE_FIELDS: SmarterDictType = {
    # what a clone does not copy: it is a new, undeployed vectorstore.
    "status": VectorstoreStatus.PENDING,
    "status_message": "",
    "index_name": "",
    "endpoint_url": "",
    "api_key_secret": None,
    "vector_count": 0,
    "stats": {},
    "deployment": {},
    "deployed_at": None,
    "last_checked_at": None,
    "last_snapshot_at": None,
    "last_maintenance_at": None,
}
"""The fields that a clone, which is a new vectorstore that is not deployed, does not copy, and their values in it."""

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.VECTORSTORE_LOGGING])

SORT_FIELDS = {
    **DEFAULT_SORT_FIELDS,
    "database": "backend",
    "vectorCount": "vector_count",
}
"""The model field that sorts each sortable column of the Vectorstore list."""


class VectorstoreListApiView(SmarterListApiView):
    """List the vectorstores that the user owns, those shared with them, or both."""

    model = VectorstoreMeta
    serializer_class = VectorstoreSerializer
    listview_cache_kind = "Vectorstore"
    sort_fields = SORT_FIELDS


class VectorstoreListApiActionMixin(SmarterListApiActionView):
    """The resource settings that the clone, rename and delete views of the Vectorstore list share."""

    model = VectorstoreMeta
    serializer_class = VectorstoreSerializer
    id_kwarg = "vectorstore_id"
    kind_label = "Vectorstore"

    def invalidate_caches(self, user_profile: "UserProfile") -> None:
        """
        Invalidate the user's cached vectorstores, after an action has changed one.

        :param user_profile: The user's UserProfile.
        """
        invalidate_all_cached_vectorstores_for_user_profile(user_profile=user_profile)


class VectorstoreListApiCloneView(VectorstoreListApiActionMixin, SmarterListApiCloneView):
    """
    Clone a vectorstore that the user may read: a new, undeployed vectorstore with the same spec, owned by the user.

    Its documents and database are not copied. Deploy it, and add documents, to use it.
    """

    def clone_row(self, user_profile: "UserProfile", row: models.Model, new_name: str) -> models.Model:
        """
        Copy the vectorstore's spec and tags to a new, undeployed vectorstore, without its index's name.

        :param user_profile: The clone's owner.
        :param row: The vectorstore.
        :param new_name: The clone's name.
        :returns: The clone.
        :raises SmarterListActionRefusedError: 409, if the user has a vectorstore named ``new_name``.
        """
        if VectorstoreMeta.objects.filter(user_profile=user_profile, name=new_name).exists():
            raise SmarterListActionRefusedError(
                f"You already have a vectorstore named {new_name}.", HTTPStatus.CONFLICT
            )
        source = getattr(row, "tags_list")
        with transaction.atomic():
            clone = VectorstoreMeta.objects.get(pk=row.pk)
            clone.pk = None
            clone.name = new_name
            clone.user_profile = user_profile
            for field, value in STATE_FIELDS.items():
                setattr(clone, field, value)
            spec = dict(clone.spec or {})
            spec.setdefault("index", {}).pop("name", None)
            clone.spec = spec
            clone.save()
            clone.tags.set(source)
        return clone


class VectorstoreListApiDeleteView(VectorstoreListApiActionMixin, SmarterListApiDeleteView):
    """Delete a vectorstore that the user owns, and its database and data, unless deletionProtection is enabled."""

    def delete_row(self, row: models.Model) -> str:
        """
        Delete the vectorstore and its API key Secret, or queue its deletion if it was deployed.

        A deployed vectorstore is deleting until the infrastructure worker has destroyed its database
        (:func:`~smarter.apps.backoffice.vectorstore.tasks.queue.queue_delete_vectorstore`).

        :param row: The vectorstore.
        :returns: The message that confirms it.
        :raises SmarterListActionRefusedError: If the service refuses, e.g. because of deletionProtection.
        """
        try:
            deleted = queue.queue_delete_vectorstore(VectorstoreService(row))  # type: ignore[arg-type]
        except VectorstoreServiceError as e:
            raise SmarterListActionRefusedError(e.message) from e
        if not deleted:
            return f"Vectorstore {row.pk} is being deleted."
        return f"Vectorstore {row.pk} deleted."


class VectorstoreListApiRenameView(VectorstoreListApiActionMixin, SmarterListApiRenameView):
    """Rename a vectorstore that the user owns.

    Its database keeps its index name, and its server its Kubernetes name.
    """

    def rename_row(self, row: models.Model, new_name: str) -> None:
        """
        Rename the vectorstore, unless its owner has one with the new name.

        :param row: The vectorstore.
        :param new_name: Its new name.
        :raises SmarterListActionRefusedError: 409, if a vectorstore named ``new_name`` exists.
        """
        owner = getattr(row, "user_profile")
        if VectorstoreMeta.objects.filter(user_profile=owner, name=new_name).exists():
            raise SmarterListActionRefusedError(f"A vectorstore named {new_name} exists.", HTTPStatus.CONFLICT)
        super().rename_row(row, new_name)
