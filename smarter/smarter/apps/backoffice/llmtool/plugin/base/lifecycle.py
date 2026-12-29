"""
Creates, updates, saves, deletes and clones a plugin.

A plugin is several rows, which are written in one transaction: either all of them are saved, or none is. Each change
sends its signal (:mod:`smarter.apps.backoffice.llmtool.signals.plugin`).
"""

import copy
import re
from typing import Optional, Type, Union

from django.db import models, transaction

from smarter.apps.backoffice.llmtool.models import (
    PluginDataBase,
    PluginMeta,
    PluginPrompt,
    PluginSelector,
)
from smarter.apps.backoffice.llmtool.signals import (
    plugin_cloned,
    plugin_created,
    plugin_deleted,
    plugin_deleting,
    plugin_updated,
)
from smarter.apps.core.account.models import UserProfile
from smarter.lib import logging
from smarter.lib.django.models.utils import assign_changed_fields, tags_changed
from smarter.lib.typing import SmarterDictType

from .caching import PluginCaching
from .common import (
    PLUGIN_KEY,
    SmarterPluginError,
    should_log,
)
from .readiness import PluginReadiness

logger = logging.getSmarterLogger(__name__, condition_func=should_log)


def save_changed_fields(instance: models.Model, fields: SmarterDictType) -> bool:
    """
    Assign the fields to a row, and save it if it is new or if any of them changed.

    Every deploy applies the built-in plugins again. A record whose values are unchanged is not
    saved again, so that its updated_at, post_save receivers and caches are left alone. See
    :func:`~smarter.lib.django.models.utils.assign_changed_fields`.

    :param instance: The row.
    :param fields: Its new values, by field name.
    :returns: Whether the row was saved.
    """
    is_new = instance.pk is None
    fields_changed = assign_changed_fields(instance, fields)
    if not fields_changed and not is_new:
        return False
    instance.save()
    return True


def name_of_copy(plugin_name: str) -> str:
    """
    Return the name of a plugin's copy: ``name (copy)``, then ``name (copy2)``, ``name (copy3)`` and so on.

    :param plugin_name: The name of the plugin that is copied, which may be a copy itself.
    :returns: The copy's name.
    """
    # "(copy)" or "(copy<number>)" at the end of the name. group(1) is the number, empty for "(copy)".
    match = re.search(r"\(copy(\d*)\)$", plugin_name)
    if not match:
        return f"{plugin_name} (copy)"
    copy_number = int(match.group(1) or 1)
    original_name = plugin_name[: match.start()]
    return f"{original_name}(copy{copy_number + 1})"


def copy_row(row: Union[PluginSelector, PluginPrompt, PluginDataBase], plugin_meta: PluginMeta) -> None:
    """
    Save a copy of one of a plugin's rows, for another plugin.

    Plugin data models use multi-table inheritance, so their pk is the parent link rather than
    id. Both must be cleared, otherwise save() updates the original record and re-assigns it to the
    new plugin.

    :param row: The plugin's selector, prompt or data.
    :param plugin_meta: The plugin that the copy belongs to.
    """
    row_copy = copy.deepcopy(row)
    row_copy.pk = None
    # django-stubs types id as int, but a None pk is Django's way to save() a copy.
    row_copy.id = None  # type: ignore[assignment]
    row_copy._state.adding = True  # pylint: disable=protected-access
    row_copy.plugin = plugin_meta
    row_copy.save()


class PluginLifecycle(PluginReadiness, PluginCaching):
    """
    The part of a plugin that writes its rows, and sends the signals of its lifecycle.

    A plugin that is constructed with a manifest creates, or updates, itself. A row whose values did not change is not
    saved again.
    """

    @property
    def persisted(self) -> bool:
        """
        Return whether :meth:`create` or :meth:`update` has written the current manifest to the database.

        A plugin that is constructed with a manifest creates, or updates, itself. A manifest broker checks this, so that
        applying a manifest writes the plugin once, rather than once in the constructor and again in ``apply()``.
        """
        return self._manifest is not None and self._persisted_manifest is self._manifest

    def create(self):
        """
        Create a plugin from either yaml or a dictionary.

        :returns: True if the plugin was created, or updated because it already exists.
        :raises SmarterPluginError: If the plugin manifest, or the user profile that will own the plugin, is not set.
        """
        if not self._manifest:
            raise SmarterPluginError("Plugin manifest is not set.")

        def committed(plugin: PluginMeta):
            """
            Set the plugin's id, and send ``plugin_created``, once the transaction is committed.

            :param plugin: The new plugin's PluginMeta.
            """
            plugin_id: int = plugin.id if isinstance(plugin, PluginMeta) else None  # type: ignore[reportOptionalMemberAccess]
            self.id = plugin_id
            plugin_created.send(sender=self.__class__, plugin=self)

        if self.plugin_meta:
            return self.update()

        meta_data = self.plugin_meta_django_model
        if not meta_data:
            # plugin_meta_django_model is empty only without a user profile: the plugin would have no owner.
            raise SmarterPluginError(f"Plugin {self._manifest.metadata.name} has no user profile to own it.")

        with self.cached_rows_refreshed_on_failure(), transaction.atomic():
            plugin_meta = PluginMeta.objects.create(**meta_data)
            plugin_meta.tags.set(self._manifest_tags())
            self._create_rows(plugin_meta)

        transaction.on_commit(lambda: committed(plugin=plugin_meta))
        self._persisted_manifest = self._manifest

        return True

    def _manifest_tags(self) -> set[str]:
        """
        Return the manifest's tags, which are set apart from the other fields, through a TaggableManager.

        :returns: The tags, empty if the manifest has none.
        """
        if not self._manifest or not self._manifest.metadata.tags:
            return set()
        return set(self._manifest.metadata.tags)

    def _create_rows(self, plugin_meta: PluginMeta) -> None:
        """
        Create the plugin's selector, prompt and data from its manifest.

        :param plugin_meta: The plugin's new ``PluginMeta``, which the rows belong to.
        """
        rows: list[tuple[Type[models.Model], Optional[SmarterDictType]]] = [
            (PluginSelector, self.plugin_selector_django_model),
            (PluginPrompt, self.plugin_prompt_django_model),
            (self.plugin_data_class, self.plugin_data_django_model),
        ]
        for model_class, fields in rows:
            if fields is not None:
                fields[PLUGIN_KEY] = plugin_meta
                model_class.objects.create(**fields)  # type: ignore[attr-defined]

    def update(self):
        """
        Update a plugin.

        :returns: True if the plugin was updated successfully, False otherwise.
        :raises SmarterPluginError: If the plugin manifest is not set or the plugin does not exist.
        """

        def committed():
            """Send ``plugin_updated``, and load the plugin again, once the transaction is committed."""
            plugin_updated.send(sender=self.__class__, plugin=self)
            plugin_meta = self.plugin_meta
            # the id setter loads the PluginMeta of an id, so there is nothing to set without one.
            if isinstance(plugin_meta, PluginMeta):
                self.id = plugin_meta.id

        if not self.manifest:
            raise SmarterPluginError("Plugin manifest is not set.")

        plugin_meta_django_model = self.plugin_meta_django_model
        if not plugin_meta_django_model:
            account_number = self.user_profile.account.account_number if self.user_profile else "Unknown"
            raise SmarterPluginError(
                f"Plugin {self.manifest.metadata.name} for account {account_number} does not exist."
            )

        plugin_selector_django_model = self.plugin_selector_django_model
        plugin_prompt_django_model = self.plugin_prompt_django_model
        plugin_data_django_model = self.plugin_data_django_model

        with self.cached_rows_refreshed_on_failure(), transaction.atomic():
            changed = self._update_meta(plugin_meta_django_model)

            # the selector and prompt are read from the database, not the cache, and created if the
            # plugin has none: a cached row can be one that a failed apply wrote and rolled back.
            if not isinstance(plugin_selector_django_model, dict):
                raise SmarterPluginError(f"Plugin {self.manifest.metadata.name} manifest has no selector.")
            plugin_selector = self.stored_or_new_row(PluginSelector)
            changed = save_changed_fields(plugin_selector, plugin_selector_django_model) or changed
            self._plugin_selector = plugin_selector

            if not isinstance(plugin_prompt_django_model, dict):
                raise SmarterPluginError(f"Plugin {self.manifest.metadata.name} manifest has no prompt.")
            plugin_prompt = self.stored_or_new_row(PluginPrompt)
            changed = save_changed_fields(plugin_prompt, plugin_prompt_django_model) or changed
            self._plugin_prompt = plugin_prompt

            if isinstance(plugin_data_django_model, dict) and isinstance(self.plugin_data, self.plugin_data_class):
                changed = save_changed_fields(self.plugin_data, plugin_data_django_model) or changed
            else:
                raise SmarterPluginError(
                    f"PluginData of type {type(self.plugin_data)} is not {self.plugin_data_class.__class__.__name__}."
                )

        if changed:
            self.cache_invalidations()
            transaction.on_commit(committed)
        elif self.plugin_meta:
            self.id = self.plugin_meta.id
        self._persisted_manifest = self._manifest

        return True

    def _update_meta(self, fields: SmarterDictType) -> bool:
        """
        Update the plugin's ``PluginMeta`` and its tags from its manifest.

        :param fields: The fields of the ``PluginMeta``, as :attr:`plugin_meta_django_model` gives them.
        :returns: Whether anything changed.
        :raises SmarterPluginError: If the plugin has no ``PluginMeta``.
        """
        plugin_meta = self.plugin_meta
        if not isinstance(plugin_meta, PluginMeta):
            raise SmarterPluginError("PluginMeta is not set or is not a PluginMeta instance.")
        read_only_attrs = ["id", "user_profile", "name", "created_at", "updated_at"]
        writable_fields = {attr: value for attr, value in fields.items() if attr not in read_only_attrs}
        changed = save_changed_fields(plugin_meta, writable_fields)
        tags = self._manifest_tags()
        if tags_changed(plugin_meta, list(tags)):
            plugin_meta.tags.set(tags)
            changed = True
        return changed

    def save(self):
        """
        Save a plugin.

        :returns: True if the plugin was saved successfully, False otherwise.
        :raises SmarterPluginError: If the plugin meta, selector, prompt, or data is not set or is not the correct
            instance.
        """

        def committed():
            """Send ``plugin_updated``, once the transaction is committed."""
            plugin_updated.send(sender=self.__class__, plugin=self)

        if not self.ready:
            logger.warning("Plugin is not ready. Cannot save.")
            return False

        with transaction.atomic():
            if isinstance(self.plugin_meta, PluginMeta):
                self.plugin_meta.save()
            else:
                raise SmarterPluginError("PluginMeta is not set or is not a PluginMeta instance.")

            if isinstance(self.plugin_selector, PluginSelector):
                self.plugin_selector.save()
            else:
                raise SmarterPluginError("PluginSelector is not set or is not a PluginSelector instance.")

            if isinstance(self.plugin_prompt, PluginPrompt):
                self.plugin_prompt.save()
            else:
                raise SmarterPluginError("PluginPrompt is not set or is not a PluginPrompt instance.")

            if isinstance(self.plugin_data, self.plugin_data_class):
                self.plugin_data.save()
            else:
                raise SmarterPluginError("PluginData is not set or is not a PluginData instance.")

        transaction.on_commit(committed)
        return True

    def delete(self):
        """
        Delete a plugin, with its selector, prompt and data.

        A plugin that isn't ready is deleted too, e.g. one that is missing its selector or prompt.

        :returns: True if the plugin was deleted, False if it has no PluginMeta to delete.
        """

        def committed():
            """Send ``plugin_deleted``, once the transaction is committed."""
            plugin_deleted.send(
                sender=self.__class__, plugin=self, plugin_meta=self.plugin_meta, plugin_name=plugin_name
            )

        plugin_meta = self.plugin_meta
        if not isinstance(plugin_meta, PluginMeta):
            return False

        plugin_name = self.name
        with transaction.atomic():
            plugin_deleting.send(sender=self.__class__, plugin=self, plugin_meta=plugin_meta)
            # the selector (with its history), the prompt and the data cascade from the PluginMeta.
            # Deleting through it, rather than through each of them, also deletes a plugin that isn't
            # ready because one of them is missing.
            plugin_meta.delete()

            self._plugin_data = None
            self._plugin_prompt = None
            self._plugin_selector = None
            self._plugin_meta = None

            self._plugin_data_serializer = None
            self._plugin_prompt_serializer = None
            self._plugin_selector_serializer = None
            self._plugin_meta_serializer = None

        transaction.on_commit(committed)
        return True

    def clone(self, new_name: Optional[str] = None, user_profile: Optional[UserProfile] = None):
        """
        Clone a plugin.

        :param new_name: The new name for the cloned plugin. If None, a name will be generated.
        :param user_profile: The owner of the cloned plugin. If None, the clone has the same owner as the plugin.
        :returns: The id of the cloned plugin if successful, False otherwise.
        :raises SmarterPluginError: If the plugin is not ready.
        """

        def committed():
            """Send ``plugin_cloned``, once the transaction is committed."""
            plugin_cloned.send(sender=self.__class__, plugin=self)

        if not self.ready:
            return False

        with transaction.atomic():
            plugin_meta_copy = copy.deepcopy(self.plugin_meta)
            if isinstance(plugin_meta_copy, PluginMeta):
                # django-stubs types id as int, but a None pk is Django's way to save() a copy.
                plugin_meta_copy.id = None  # type: ignore[assignment]
                plugin_meta_copy.name = new_name or name_of_copy(str(self.name))
                if user_profile is not None:
                    plugin_meta_copy.user_profile = user_profile
                # a clone has its owner's default sharing, which is private, whoever shared the original.
                plugin_meta_copy.sharing = PluginMeta.default_sharing(plugin_meta_copy.user_profile)
                plugin_meta_copy.save()
                if isinstance(self.plugin_meta, PluginMeta):
                    plugin_meta_copy.tags.set(self.plugin_meta.tags.all())
                plugin_meta_copy.refresh_from_db()

                for row in (self.plugin_selector, self.plugin_prompt, self.plugin_data):
                    if row is not None:
                        copy_row(row, plugin_meta_copy)

        transaction.on_commit(committed)
        return plugin_meta_copy.id if plugin_meta_copy else None  # type: ignore[reportOptionalMemberAccess]
