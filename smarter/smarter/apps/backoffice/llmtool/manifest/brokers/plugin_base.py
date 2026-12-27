# pylint: disable=W0718,C0302
"""The base class of the brokers of every kind of plugin."""

from typing import List, Optional, Type, Union

from django.core import serializers
from django.db.models import Q, QuerySet
from django.forms.models import model_to_dict
from django.http import HttpRequest
from pydantic import BaseModel

from smarter.apps.backoffice.llmtool.manifest.controller import PluginController
from smarter.apps.backoffice.llmtool.manifest.models.common.plugin.metadata import (
    SAMPluginCommonMetadata,
)
from smarter.apps.backoffice.llmtool.manifest.models.common.plugin.spec import (
    SAMPluginCommonSpecPrompt,
    SAMPluginCommonSpecSelector,
)
from smarter.apps.backoffice.llmtool.manifest.models.common.plugin.status import (
    SAMPluginCommonStatus,
)
from smarter.apps.backoffice.llmtool.manifest.models.enum import SAMPluginSpecCommonData
from smarter.apps.backoffice.llmtool.models import (
    PluginDataBase,
    PluginMeta,
    PluginPrompt,
    PluginSelector,
)
from smarter.apps.backoffice.llmtool.plugin.base import PluginBase
from smarter.apps.backoffice.llmtool.signals import broker_ready
from smarter.apps.core.account.caching import (
    get_cached_admin_user_for_account,
    smarter_cached_objects,
)
from smarter.apps.core.account.models import User, UserProfile
from smarter.apps.core.journal.enum import SmarterJournalCliCommands
from smarter.apps.core.journal.http import SmarterJournaledJsonResponse
from smarter.apps.core.manifest.broker import (
    AbstractBroker,
    SAMDependency,
    SAMDependents,
    memoized_dependencies,
    rows_that_find,
)
from smarter.apps.core.manifest.models import AbstractSAMBase
from smarter.lib import json, logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.manifest.broker import SAMBrokerError
from smarter.lib.manifest.enum import (
    SAMKeys,
    SAMMetadataKeys,
    SCLIResponseGet,
    SCLIResponseGetData,
)
from smarter.lib.typing import SmarterDictType, required

from . import PluginSerializer, SAMPluginBrokerError

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PLUGIN_LOGGING])


class SAMPluginBaseBroker(AbstractBroker[PluginDataBase, PluginMeta]):
    """
    Smarter API Plugin Manifest Broker.

    This class is responsible for
    common tasks including portions of the apply().
    """

    _plugin: Optional[PluginBase] = None
    _plugin_meta: Optional[PluginMeta] = None
    _plugin_prompt: Optional[PluginPrompt] = None
    _plugin_status: Optional[SAMPluginCommonStatus] = None
    _orm_instance: Optional[PluginDataBase] = None

    plugin_class: Optional[str] = None
    """
    The ``PluginMeta.plugin_class`` of this broker's kind, e.g. ``api`` for ApiPlugin.

    Plugin names are unique per user profile, not per plugin class, so every ``PluginMeta``
    lookup is filtered by it. Otherwise ``get`` of one plugin kind returns the plugins of every
    kind, and ``describe`` of a plugin with another kind's broker fails.
    """

    def init_manifest_from_data(self, manifest_class: Type[AbstractSAMBase]) -> None:
        """
        Build the broker's manifest from the client's manifest data, when the broker isn't ready yet.

        A broker with no manifest data, manifest or plugin is normal for a command that needs no
        resource, e.g. ``example-manifest``, ``json-schema`` or ``get`` of a list, so that case is
        logged at DEBUG. A command that does need a ready broker still fails later with
        ``SAMBrokerNotReadyError``. The manifest data's kind was checked when it was set.

        :param manifest_class: The Pydantic manifest model of this broker's kind, e.g. ``SAMStaticPlugin``.
        """
        if self.ready:
            return
        has_data = self.manifest_data is not None
        has_source = has_data or bool(self.manifest) or bool(self.plugin)
        if not has_source:
            logger.debug(
                "No manifest data nor existing Plugin provided for %s broker.",
                self.kind,
            )
            return
        if not has_data:
            return
        manifest = manifest_class.model_validate(self.manifest_sections)
        self._manifest = manifest
        logger.debug(
            "initialized manifest from manifest data for %s %s",
            self.kind,
            manifest.metadata.name,
        )

    def plugin_init(self) -> None:
        """Initialize the plugin model instance."""
        self._plugin = None
        self._plugin_meta = None
        self._plugin_prompt = None
        self._plugin_status = None
        self._manifest = None

    ORMMetaModelClass = PluginMeta
    """The Django ORM model that holds the resource's name and owner: :class:`PluginMeta`."""

    def plugin_meta_queryset(self) -> QuerySet[PluginMeta]:
        """
        Return the ``PluginMeta`` rows of this broker's plugin class.

        :returns: The PluginMeta rows whose ``plugin_class`` is :attr:`plugin_class`.
        """
        if self.plugin_class is None:
            return PluginMeta.objects.all()
        return PluginMeta.objects.filter(plugin_class=self.plugin_class)

    @property
    def orm_meta_instance(self) -> Optional[PluginMeta]:
        """
        Return the ``PluginMeta`` of this broker, if it is of this broker's plugin class.

        :returns: The PluginMeta instance, or None.
        """
        meta = self._orm_meta_instance
        if meta is not None and self.plugin_class is not None and meta.plugin_class != self.plugin_class:  # type: ignore[attr-defined]
            return None
        return meta  # type: ignore[return-value]

    @property
    def formatted_class_name(self) -> str:
        """
        Return the formatted class name for logging purposes.

        :return: The formatted class name.
        :rtype: str
        """
        class_name = f"{__name__}.{SAMPluginBaseBroker.__name__}[{id(self)}]"
        return self.formatted_text(class_name)

    @property
    def orm_instance(self) -> Optional[PluginDataBase]:
        """
        Return the Django ORM model instance for the broker.

        :return: The Django ORM model instance for the broker.
        :rtype: Optional[TimestampedModel]
        """
        if self._orm_instance:
            return self._orm_instance

        if not self.name:
            logger.debug(
                "no name provided for %s, cannot retrieve ORM instance",
                self.kind,
            )
            return None
        if not self.user_profile:
            logger.debug(
                "no user_profile provided for %s, cannot retrieve ORM instance",
                self.kind,
            )
            return None

        try:
            # first try to get the PluginDataBase instance for the name & authenticated user_profile
            return self._orm_instance_for_plugin_meta()
        except PluginDataBase.DoesNotExist:
            # next try with the account admin's user profile, and then with the Smarter platform admin's.
            return self._orm_instance_for_account_admin()
        # pylint: disable=broad-except
        except Exception as e:
            logger.error(
                "error retrieving %s for %s owned by %s: %s",
                PluginDataBase.__name__,
                self.name,
                self.user_profile,
                e,
                exc_info=True,
            )
            return None

    def _orm_instance_for_plugin_meta(self) -> Optional[PluginDataBase]:
        """
        Return the ``PluginDataBase`` of this broker's ``plugin_meta``, and remember its ``PluginMeta``.

        :returns: The PluginDataBase instance, or None if the broker has no ``plugin_meta``.
        :raises PluginDataBase.DoesNotExist: If the ``plugin_meta`` has no PluginDataBase.
        """
        logger.debug(
            "attempting to retrieve %s for %s owned by %s",
            PluginDataBase.__name__,
            self.name,
            self.user_profile,
        )
        if self.plugin_meta:
            self._orm_instance = PluginDataBase.objects.get(plugin=self.plugin_meta)
        if self._orm_instance:
            logger.debug(
                "retrieved %s instance: %s for %s owned by %s",
                PluginDataBase.__name__,
                serializers.serialize("json", [self._orm_instance]),  # type: ignore
                self.name,
                self.user_profile,
            )
        else:
            logger.debug(
                "no %s instance found for %s owned by %s",
                PluginDataBase.__name__,
                self.name,
                self.user_profile,
            )
        if self._orm_instance:
            self._orm_meta_instance = self._orm_instance.plugin
            logger.debug(
                "retrieved meta instance %s",
                self._orm_meta_instance,
            )
            self._plugin_meta = self._orm_meta_instance  # type: ignore
            logger.debug(
                "set plugin_meta from self._orm_meta_instance %s",
                self._plugin_meta,
            )
        else:
            logger.debug(
                "no meta instance found for %s",
                self.name,
            )

        return self._orm_instance

    def _orm_instance_for_account_admin(self) -> Optional[PluginDataBase]:
        """
        Return the ``PluginDataBase`` of the plugin with this broker's name that the account's admin owns.

        The admin's private plugin is found only if this broker's user may read it. If the account's
        admin has no such plugin, the Smarter platform admin's is returned instead.

        :returns: The PluginDataBase instance, or None if neither admin has the plugin, or on an unexpected error.
        """
        account_admin_user = get_cached_admin_user_for_account(account=self.account)  # type: ignore
        account_admin_user_profile = UserProfile.get_cached_object(user=account_admin_user)  # type: ignore
        try:
            logger.debug(
                "attempting to retrieve %s for %s owned by %s.",
                self.ORMModelClass.__name__,
                self.name,
                account_admin_user_profile,
            )
            admins_plugins = self.plugin_meta_queryset().filter(user_profile=account_admin_user_profile)
            # the admin's private plugin is not found for another user.
            plugin_meta = admins_plugins.with_read_permission_for(self.user).get(name=self.name)  # type: ignore[attr-defined]
            self._orm_instance = PluginDataBase.objects.get(plugin=plugin_meta)
            logger.debug(
                "retrieved %s for %s owned by %s",
                PluginDataBase.__name__,
                self.name,
                account_admin_user_profile,
            )
        except (PluginDataBase.DoesNotExist, PluginMeta.DoesNotExist):
            # finally try with Smarter platform admin user_profile
            return self._orm_instance_for_smarter_admin()
        # pylint: disable=broad-except
        except Exception as e:
            logger.error(
                "unexpected error retrieving %s for %s owned by %s: %s",
                PluginDataBase.__name__,
                self.name,
                account_admin_user_profile,
                e,
            )
            return None
        return self._orm_instance

    def _orm_instance_for_smarter_admin(self) -> Optional[PluginDataBase]:
        """
        Return the ``PluginDataBase`` of the plugin with this broker's name that the Smarter platform admin owns.

        :returns: The PluginDataBase instance, or None if there is none, or on an unexpected error.
        """
        smarter_admin_user_profile = smarter_cached_objects.smarter_admin_user_profile
        try:
            logger.debug(
                "attempting to retrieve %s for %s owned by %s.",
                self.ORMModelClass.__name__,
                self.name,
                smarter_admin_user_profile,
            )
            plugin_meta = self.plugin_meta_queryset().get(user_profile=smarter_admin_user_profile, name=self.name)
            self._orm_instance = PluginDataBase.objects.get(plugin=plugin_meta)
            logger.debug(
                "retrieved %s for %s owned by %s",
                PluginDataBase.__name__,
                self.name,
                smarter_admin_user_profile,
            )
        except (PluginDataBase.DoesNotExist, PluginMeta.DoesNotExist):
            logger.warning(
                "%s does not exist for %s owned by %s",
                PluginDataBase.__name__,
                self.name,
                self.user_profile,
            )
            return None
        # pylint: disable=broad-except
        except Exception as e:
            logger.error(
                "unexpected error retrieving %s for %s owned by %s: %s",
                PluginDataBase.__name__,
                self.name,
                smarter_admin_user_profile,
                e,
            )
            return None
        return self._orm_instance

    @property
    def ready(self) -> bool:
        """
        Check if the broker is ready for operations.

        This property determines whether the broker has been properly initialized
        and is ready to perform its functions. A broker is considered ready if
        it has a valid manifest loaded, either from raw data, a manifest dict, or
        existing Django ORM models.

        :returns: ``True`` if the broker is ready, ``False`` otherwise.
        :rtype: bool
        """
        retval = super().ready
        if not retval:
            logger.debug("AbstractBroker is not ready for %s", self.kind)
            return False
        try:
            has_manifest = bool(self.manifest)
        except SAMPluginBrokerError:
            # a plugin whose rows are incomplete has no manifest to describe, but its broker can
            # still delete it, or apply a manifest that completes it.
            has_manifest = False
        retval = has_manifest or bool(self.plugin) or bool(self.orm_meta_instance)
        logger.debug(
            "manifest or orm presence indicates ready=%s for %s",
            retval,
            self.kind,
        )
        if retval:
            self.send_broker_ready(broker_ready)
        return retval

    def plugin_meta_in_account(self) -> Optional[PluginMeta]:
        """
        Return the PluginMeta that applying this broker's manifest would update, if it exists.

        A plugin that is applied updates the plugin of its name in the user's own account, which another
        user may own, rather than :attr:`plugin_meta`, which may also be a plugin that another account
        shares. See :attr:`smarter.apps.backoffice.llmtool.plugin.base.PluginBase.plugin_meta`.

        :returns: The PluginMeta of this name in the user's account, or None.
        """
        if not self.user_profile or not self.name:
            return None
        return PluginMeta.find_in_account(self.user_profile, self.name)

    def delete_plugin(self, command: SmarterJournalCliCommands) -> SmarterJournaledJsonResponse:
        """
        Delete this broker's plugin, ready or not, once nothing depends on it.

        A plugin that isn't ready, e.g. one that is missing its selector or prompt, is deleted too:
        otherwise it could never be deleted, nor applied again under its name. See
        :meth:`smarter.apps.backoffice.llmtool.plugin.base.PluginBase.delete`.

        :param command: The journal command, ``delete``.
        :returns: An ok response.
        :raises SAMBrokerError: If the plugin has dependencies, or its deletion fails.
        """
        self.verify_no_dependencies(command)
        plugin = self.plugin
        plugin_name = self.plugin_meta.name if self.plugin_meta else self.name
        try:
            if plugin is not None:
                plugin.delete()
        except Exception as e:
            raise SAMBrokerError(
                f"{self.formatted_class_name} {plugin_name} delete failed",
                thing=self.kind,
                command=command,
            ) from e
        # the base class's: the plugin's own cached copies are gone, and the signal refreshes the owner's list.
        super().cache_invalidations()
        return self.json_response_ok(command=command, data={})

    @property
    def plugin(self) -> Optional[PluginBase]:
        """
        Smarter API Plugin Manifest Broker.

        This abstract base class provides shared functionality for plugin brokers, including common logic for applying manifest data to Django ORM models. Subclasses must implement the `plugin_data` property to specify the concrete plugin data model.

        Responsibilities include:

        - Handling common tasks for plugin brokers, such as updating metadata and synchronizing manifest data.
        - Providing a standardized `apply()` method to copy manifest data to the database, with validation and logging.
        - Mapping manifest model metadata to the correct plugin class via `PluginController`.

        :param plugin: The plugin instance mapped from manifest metadata. May be set by subclasses or via `PluginController`.
        :type plugin: Optional[PluginBase]
        :param plugin_meta: The plugin metadata ORM instance. May be set by subclasses or resolved by name/account.
        :type plugin_meta: Optional[PluginMeta]
        :param plugin_data: The plugin data ORM instance. Must be implemented by subclasses.
        :type plugin_data: Optional[PluginDataBase]

        .. attention::

            The `PluginController` is used to map manifest metadata to the correct plugin class instance.

        .. error::
            Any error during manifest application, plugin resolution, or database update is logged and may raise an exception.

        .. seealso::

            :class:`AbstractBroker`
            :class:`PluginBase`
            :class:`PluginMeta`
            :class:`PluginDataBase`
            :class:`PluginController`

        **Example usage**::

            class MyPluginBroker(SAMPluginBaseBroker):
                @property
                def plugin_data(self):
                    return MyPluginData.objects.get(...)

            broker = MyPluginBroker(...)
            broker.apply(request, manifest_data=manifest_dict)
        """
        if self._plugin:
            return self._plugin
        if not self.user:
            raise SAMBrokerError(
                message="No user set for the broker",
                thing=self.thing,
                command=SmarterJournalCliCommands.PROMPT,
            )
        if not self.user_profile:
            raise SAMBrokerError(
                message="No user profile set for the broker",
                thing=self.thing,
                command=SmarterJournalCliCommands.PROMPT,
            )
        # pass the client's manifest dict straight to the controller. Don't store it in
        # self._manifest, which subclasses expect to hold a Pydantic model.
        manifest = self._manifest or self.manifest_data

        controller = PluginController(
            request=self.smarter_request,
            user_profile=self.user_profile,
            manifest=manifest,  # type: ignore
            plugin_meta=self.plugin_meta if not manifest else None,
            name=self.name,
        )
        self._plugin = controller.obj
        if isinstance(self._plugin, PluginBase):
            logger.debug(
                "resolved plugin=%s, user_profile=%s",
                self._plugin,
                self.user_profile,
            )
        else:
            logger.warning(
                "could not resolve plugin. manifest=%s, plugin_meta=%s, name=%s, user_profile=%s.",
                manifest,
                self._plugin_meta,
                self.name,
                self.user_profile,
            )
        return self._plugin

    @classmethod
    def dependents(cls, instance: PluginMeta) -> SAMDependents:
        """Return the LLMClients that use a plugin, and the Catalogs that are loaded from it.

        :param instance: The PluginMeta.
        :type instance: PluginMeta
        :return: The LLMClients that list the plugin in their ``spec.plugins``, and the Catalogs whose
            ``spec.source.plugin`` finds it.
        :rtype: SAMDependents
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.core.platform.sam.kinds import SAMKinds
        from smarter.apps.frontoffice.catalog.models import Catalog
        from smarter.apps.frontoffice.catalog.sources import source_plugin
        from smarter.apps.frontoffice.llmclient.models import LLMClient, LLMClientPlugin

        llmclients = LLMClient.objects.filter(
            id__in=LLMClientPlugin.objects.filter(plugin_meta=instance).values("llmclient_id")
        )
        named = Catalog.objects.filter(source__plugin__iexact=instance.name)
        catalogs = rows_that_find(named, instance, source_plugin)
        return [(SAMKinds.LLM_CLIENT.value, llmclients), (SAMKinds.CATALOG.value, catalogs)]

    @classmethod
    def references(cls, instance: PluginMeta) -> SAMDependents:
        """Return the resources that a plugin uses.

        Every plugin uses the Provider that its ``spec.prompt.provider`` names. An SqlPlugin and an
        ApiPlugin also use their Connection, a WebsearchPlugin and an ImageSearchPlugin the Secret of their search
        api key, and a FileLibraryPlugin its FileStore, or the Secrets that open its files' source.

        :param instance: The plugin's PluginMeta.
        :type instance: PluginMeta
        :return: Its Provider, Connection, FileStore and Secrets, of those that it has.
        :rtype: SAMDependents
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.backoffice.connection.models import (
            ApiConnection,
            SqlConnection,
        )
        from smarter.apps.backoffice.llmtool.models import (
            PluginDataApi,
            PluginDataFileLibrary,
            PluginDataImageSearch,
            PluginDataSql,
            PluginDataWebsearch,
            PluginPrompt,
        )
        from smarter.apps.backoffice.provider.manifest.brokers.provider import (
            SAMProviderBroker,
        )
        from smarter.apps.backoffice.storage.models import FileStore
        from smarter.apps.core.platform.sam.kinds import SAMKinds
        from smarter.apps.core.secret.models import Secret
        from smarter.apps.core.secret.utils import usable_secret

        # these plugins name their Secrets, and find them each time that they are called.
        secret_names: List[Optional[str]] = []
        secret_ids: List[int] = []
        for image_search in PluginDataImageSearch.objects.filter(plugin=instance):
            secret_names.append(image_search.api_key_secret_name)
        file_store_ids = []
        for file_library in PluginDataFileLibrary.objects.filter(plugin=instance):
            file_store_ids.append(file_library.file_store_id)  # type: ignore[attr-defined]
            secret_names.append(file_library.cloudfront_private_key_secret_name)
            secret_names.append(file_library.oauth_client_secret_secret_name)
            secret_names.append(file_library.service_account_key_secret_name)
            token_ids = (file_library.oauth_access_token_id, file_library.oauth_refresh_token_id)
            secret_ids.extend(token_id for token_id in token_ids if token_id is not None)
        for secret_name in secret_names:
            secret = usable_secret(secret_name, instance.user_profile.user) if secret_name else None
            if secret is not None:
                secret_ids.append(secret.pk)
        websearch_secret_ids = PluginDataWebsearch.objects.filter(plugin=instance).values("search_api_key_id")

        provider_name = PluginPrompt.objects.filter(plugin=instance).values_list("provider", flat=True).first()
        return [
            (SAMKinds.PROVIDER.value, SAMProviderBroker.providers_named(provider_name, instance.user_profile)),
            (
                SAMKinds.SQL_CONNECTION.value,
                SqlConnection.objects.filter(
                    id__in=PluginDataSql.objects.filter(plugin=instance).values("connection_id")
                ),
            ),
            (
                SAMKinds.API_CONNECTION.value,
                ApiConnection.objects.filter(
                    id__in=PluginDataApi.objects.filter(plugin=instance).values("connection_id")
                ),
            ),
            (
                SAMKinds.SECRET.value,
                Secret.objects.filter(Q(id__in=websearch_secret_ids) | Q(id__in=secret_ids)),
            ),
            (SAMKinds.FILE_STORE.value, FileStore.objects.filter(pk__in=[pk for pk in file_store_ids if pk])),
        ]

    @property
    def dependency_tree_instance(self) -> Optional[PluginMeta]:
        """The plugin's PluginMeta, which the resources that use the plugin refer to.

        :return: The PluginMeta, or None if the plugin does not exist.
        :rtype: Optional[PluginMeta]
        """
        return self.plugin_meta

    @memoized_dependencies
    def dependencies(self) -> List[SAMDependency]:
        """Return brokers for the LLMClients that use this plugin.

        :return: A broker for each LLMClient that lists this plugin in its ``spec.plugins``.
        :rtype: List[SAMDependency]
        """
        return self.dependency_brokers_for(self.plugin_meta)

    @property
    def plugin_meta(self) -> Optional[PluginMeta]:
        """
        Retrieve the `PluginMeta` ORM instance associated with this broker.

        This property returns the plugin metadata object for the current plugin, resolving it by `name` and `account` if not already cached. If the metadata cannot be found, `None` is returned.

        :return: The `PluginMeta` instance for this broker, or `None` if unavailable.
        :rtype: Optional[PluginMeta]

        .. note::

            The metadata is cached after the first successful lookup for efficient repeated access.

        .. warning::

            If the plugin metadata does not exist in the database, no exception is raised; `None` is returned.

        .. seealso::

            :class:`PluginMeta`
            :meth:`SAMPluginBaseBroker.plugin`
            :meth:`SAMPluginBaseBroker.plugin_data`

        **Example usage**::

            meta = broker.plugin_meta
            if meta:
                print(meta.name, meta.account)
            else:
                print("No plugin metadata found.")
        """
        if self._plugin_meta:
            return self._plugin_meta
        if self.orm_meta_instance:
            self._plugin_meta = self.orm_meta_instance  # type: ignore
            return self._plugin_meta
        self._plugin_meta = self.plugin_meta_queryset().filter(name=self.name).with_read_permission_for(self.user).first()  # type: ignore
        if self._plugin_meta:
            logger.debug(
                "%s found for %s",
                self._plugin_meta.name,
                self._plugin_meta.user_profile,
            )
            return self._plugin_meta

        # a plugin that doesn't exist yet is created by apply(), with its selector, prompt and data,
        # in one transaction. A getter that saved a PluginMeta here, e.g. while the broker logs its
        # state, left one behind without the others whenever apply() then failed.
        return self._plugin_meta

    @plugin_meta.setter
    def plugin_meta(self, value: PluginMeta) -> None:
        """
        Reset the broker's cached plugin, PluginMeta, prompt and status, and take its account and user from a PluginMeta.

        The cached PluginMeta is cleared too, not set to ``value``, so the getter looks it up
        again. The user is the account's admin user.

        :param value: The PluginMeta, or None to only reset the cached state.
        """
        logger.debug(
            "setter called - setting PluginMeta to %s",
            value,
        )
        self._plugin_meta = value
        self._plugin = None
        self._plugin_meta = None
        self._plugin_prompt = None
        self._plugin_status = None
        if not value:
            return
        self.user_profile = None
        self.account = None
        self.user = None
        self.account = value.user_profile.account
        self.user = get_cached_admin_user_for_account(account=value.user_profile.account)

    @property
    def plugin_data(self) -> Optional[PluginDataBase]:
        """
        The plugin's data model, e.g. its PluginDataSql.

        Subclasses implement it.

        :raises NotImplementedError: Always, in this base class.
        """
        raise NotImplementedError("plugin_data property must be implemented in the subclass of SAMPluginBaseBroker")

    @property
    def SerializerClass(self) -> Type[PluginSerializer]:
        """
        Returns the serializer class for the broker.

        This property provides the serializer class definition used by the broker
        for serializing and deserializing plugin data. It returns the `PluginSerializer`
        class, which is specifically designed to handle static plugin data serialization.

        :return: The serializer class definition for the broker.
        :rtype: Type[PluginSerializer]

        **Example:**

        .. code-block:: python

            broker = SAMStaticPluginBroker()
            serializer_class = broker.SerializerClass
            print(serializer_class.__name__)
            # Output: "PluginSerializer"

        .. seealso::

            - `PluginSerializer` for static plugin data serialization.
        """
        return PluginSerializer

    # --------------------------------------------------------------------------
    # ORM to Pydantic conversion methods
    # --------------------------------------------------------------------------
    def plugin_status_pydantic(self) -> Optional[SAMPluginCommonStatus]:
        """
        Get the plugin status as a Pydantic model.

        This method retrieves the plugin status from the Django ORM model and converts it into a Pydantic model (`SAMPluginCommonStatus`). It ensures that the status information is properly formatted for use in manifest serialization and API responses.

        :return: The plugin status as a Pydantic model.
        :rtype: SAMPluginCommonStatus

        .. seealso::

            :class:`SAMPluginCommonStatus`
            :meth:`SAMPluginBaseBroker.plugin_meta`
            :meth:`SAMPluginBaseBroker.plugin`

        **Example usage**::

            status = broker.plugin_status_pydantic()
            print(status.active, status.last_updated)
        """
        if self._plugin_status:
            return self._plugin_status
        if not self.plugin_meta:
            return None
        admin = get_cached_admin_user_for_account(account=self.plugin_meta.user_profile.cached_account)
        if not admin:
            raise SAMPluginBrokerError(
                f"No admin user found for account {self.plugin_meta.user_profile.cached_account}",
                thing=self.kind,
                command=SmarterJournalCliCommands("describe"),
            )
        self._plugin_status = SAMPluginCommonStatus(
            accountNumber=required(
                self.plugin_meta.user_profile.cached_account.account_number, "plugin_meta.account.account_number"
            ),
            username=admin.username,
            recordLocator=self.plugin_meta.record_locator,
            created=required(self.plugin_meta.created_at, "plugin_meta.created_at"),
            modified=required(self.plugin_meta.updated_at, "plugin_meta.updated_at"),
        )
        return self._plugin_status

    def plugin_metadata_orm2pydantic(self) -> SAMPluginCommonMetadata:
        """
        Convert plugin metadata from the Django ORM model format to the Pydantic manifest format.

        This method transforms the plugin metadata, typically retrieved as a dictionary from the Django ORM (`PluginMeta`), into a Pydantic model (`SAMPluginCommonMetadata`). It ensures the metadata is properly camel-cased and validated for use in manifest serialization and API responses.

        :return: The plugin metadata as a Pydantic model.
        :rtype: SAMPluginCommonMetadata

        :raises SAMPluginBrokerError:
            If the plugin metadata or plugin instance is not found, or if conversion fails.

        .. error::

            Any error during conversion, such as missing metadata or invalid format, is wrapped and raised as :class:`SAMPluginBrokerError`.

        .. seealso::

            :class:`PluginMeta`
            :class:`SAMPluginCommonMetadata`
            :meth:`SAMPluginBaseBroker.plugin_meta`
            :meth:`SAMPluginBaseBroker.plugin`

        **Example usage**::

            metadata = broker.plugin_metadata_orm2pydantic()
            print(metadata.name, metadata.description)
        """
        logger.debug(
            "called for kind=%s, name=%s user=%s",
            self.kind,
            self.name,
            self.user_profile,
        )
        command = SmarterJournalCliCommands("describe")
        if not self._plugin_meta:
            raise SAMPluginBrokerError(
                f"PluginMeta {self.name} not found",
                thing=self.kind,
                command=command,
            )
        if not self.plugin:
            raise SAMPluginBrokerError(
                f"Plugin {self.name} not found",
                thing=self.kind,
                command=command,
            )
        try:
            plugin_meta_dict = model_to_dict(self._plugin_meta)
            plugin_meta_json = json.loads(json.dumps(plugin_meta_dict))
            metadata_dict = self.to_camel_case(plugin_meta_json)
            if not isinstance(metadata_dict, dict):
                raise SAMPluginBrokerError(
                    f"Model dump failed for {self.kind} {self.plugin.name}",
                    thing=self.kind,
                    command=command,
                )
            logger.debug(
                "PluginMeta %s %s",
                self.kind,
                metadata_dict,
            )
            metadata = SAMPluginCommonMetadata(**metadata_dict)
            return metadata
        except PluginMeta.DoesNotExist as e:
            raise SAMPluginBrokerError(
                f"{self.kind} PluginMeta does not exist for {self.plugin.name}",
                thing=self.kind,
                command=command,
            ) from e
        except Exception as e:
            raise SAMPluginBrokerError(message=str(e), thing=self.kind, command=command) from e

    def plugin_data_orm2pydantic(self) -> Union[SmarterDictType, BaseModel, None]:
        """
        Convert plugin data from the Django ORM model format to the Pydantic manifest format.

        This method transforms plugin data, typically retrieved as a dictionary from the Django ORM (`plugin_data`), into a format suitable for Pydantic manifest models. It handles conversion of nested structures, such as parameters, and ensures all fields are properly camel-cased and validated.

        :return: The plugin data as a dictionary formatted for Pydantic manifest models. Subclasses
            may return their Pydantic data model instead, e.g. ``ApiData``, or None if there is no plugin.
        :rtype: Union[SmarterDictType, BaseModel, None]

        :raises SAMPluginBrokerError:
            If the plugin or plugin data is not found, or if conversion fails.

        .. note::

            - This method automatically converts parameter definitions from a dict-of-dicts to a list of dicts, merging required flags for each property.
            - The conversion process expects the plugin data to follow the expected ORM structure. Unexpected formats may result in errors.

        .. error::

            Any error during conversion, such as missing plugin data or invalid format, is wrapped and raised as :class:`SAMPluginBrokerError`.

        .. seealso::

            :class:`PluginDataBase`
            :meth:`SAMPluginBaseBroker.plugin_data`
            :meth:`SAMPluginBaseBroker.plugin`
            :class:`SAMPluginSpecCommonData`
            :class:`SmarterJournalCliCommands`

        **Example usage**::

            data = broker.plugin_data_orm2pydantic()
            print(data["parameters"])
        """
        logger.debug(
            "called for kind=%s, name=%s user=%s",
            self.kind,
            self.name,
            self.user_profile,
        )
        command = SmarterJournalCliCommands("describe")
        if not self.plugin:
            raise SAMPluginBrokerError(
                f"Plugin {self.name} not found",
                thing=self.kind,
                command=command,
            )
        if not self.plugin_data:
            raise SAMPluginBrokerError(
                f"Plugin data not found for {self.kind} {self.plugin.name}",
                thing=self.kind,
                command=command,
            )
        plugin_data = model_to_dict(self.plugin_data)  # type: ignore[no-any-return]
        plugin_data = self.to_camel_case(plugin_data)
        if not isinstance(plugin_data, dict):
            raise SAMPluginBrokerError(
                f"Model dump failed for {self.kind} {self.plugin.name}",
                thing=self.kind,
                command=command,
            )

        # pylint: disable=W0105
        """
        before transform, ['parameters']['properties'] is a dict of dicts
            {
                'id': 4171,
                'plugin': 4519,
                'description': 'This SQL query retrieves the Django user record for the username provided.\n',
                'parameters': {
                    'type': 'object',
                    'required': ['username'],
                    'properties': {
                        'unit': {'enum': ['Celsius', 'Fahrenheit'], 'type': 'string', 'description': 'The temperature unit to use.'},
                        'username': {'type': 'string', 'description': 'The username to query.'}
                        },
                    'additionalProperties': False
                },
                'plugindatabasePtr': 4171,
                'connection': 955,
                'sqlQuery': "SELECT * FROM auth_user WHERE username = '{username}';\n",
                'testValues': [{'name': 'username', 'value': 'admin'}, {'name': 'unit', 'value': 'Celsius'}],
                'limit': 10
            }

            after transform, ['parameters']['properties'] becomes a list of dicts where each dict has a 'name' key
            and the value is the original dict, e.g., and, the requirements list is re-merged into the properties dicts
            as the 'required' key (true, false) in each dict:

            {
            'id': 4171,
            'plugin': 4519,
            'description': 'This SQL query retrieves the Django user record for the username provided.\n',
            'parameters': [
                {
                    'name': 'unit',
                    'enum': ['Celsius', 'Fahrenheit'],
                    'type': 'string',
                    'required': false
                    'description': 'The temperature unit to use.'
                },
                {
                    'name': 'username',
                    'type': 'string',
                    'required': true
                    'description': 'The username to query.'
                }
            ],
            'plugindatabasePtr': 4171,
            'connection': 955,
            'sqlQuery': "SELECT * FROM auth_user WHERE username = '{username}';\n",
            'testValues': [{'name': 'username', 'value': 'admin'}, {'name': 'unit', 'value': 'Celsius'}],
            'limit': 10
            }
        """
        if SAMPluginSpecCommonData.PARAMETERS.value in plugin_data:
            parameters = plugin_data[SAMPluginSpecCommonData.PARAMETERS.value]
            if (
                isinstance(parameters, dict)
                and "properties" in parameters
                and isinstance(parameters["properties"], dict)
            ):
                properties_dict = parameters["properties"]
                required_list = parameters.get("required", [])
                # Convert dict of dicts to list of dicts with 'name' and 'required' keys
                properties_list = []
                for k, v in properties_dict.items():
                    prop = {"name": k, **v}
                    prop["required"] = k in required_list
                    properties_list.append(prop)
                plugin_data[SAMPluginSpecCommonData.PARAMETERS.value] = properties_list

        return plugin_data

    @property
    def plugin_prompt_orm(self) -> Optional[PluginPrompt]:
        """
        Retrieve the `PluginPrompt` ORM instance associated with this broker.

        This property returns the plugin prompt object for the current plugin metadata. If the prompt cannot be found, `None` is returned.

        :return: The `PluginPrompt` instance for this broker, or `None` if unavailable.
        :rtype: Optional[PluginPrompt]

        .. note::

            The prompt is retrieved based on the associated `PluginMeta`.
        """
        if self._plugin_prompt:
            return self._plugin_prompt
        if self.plugin_meta is None:
            return None
        try:
            logger.debug(
                "called for kind=%s, name=%s user=%s",
                self.kind,
                self.name,
                self.user_profile,
            )
            self._plugin_prompt = PluginPrompt.get_cached_prompt_by_plugin(plugin=self.plugin_meta)
        except PluginPrompt.DoesNotExist:
            logger.warning(
                "PluginPrompt does not exist for PluginMeta %s",
                self.plugin_meta.name,
            )
            return None
        return self._plugin_prompt

    def plugin_prompt_orm2pydantic(self) -> SAMPluginCommonSpecPrompt:
        """
        Convert plugin prompt data from the Django ORM model format to the Pydantic manifest format.

        This method transforms the plugin prompt data, typically retrieved as a dictionary from the Django ORM (`PluginPrompt`), into a Pydantic model (`SAMPluginCommonSpecPrompt`). It ensures the prompt data is properly camel-cased and validated for use in manifest serialization and API responses.

        :return: The plugin prompt data as a Pydantic model.
        :rtype: SAMPluginCommonSpecPrompt
        :raises SAMPluginBrokerError:
            If the plugin prompt or plugin instance is not found, or if conversion fails.

        .. error::

            Any error during conversion, such as missing prompt data or invalid format, is wrapped and raised as :class:`SAMPluginBrokerError`.

        .. seealso::

            :class:`PluginPrompt`
            :class:`SAMPluginCommonSpecPrompt`
            :meth:`SAMPluginBaseBroker.plugin_prompt`
            :meth:`SAMPluginBaseBroker.plugin`

        **Example usage**::

            prompt = broker.plugin_prompt_orm2pydantic()
            print(prompt.template, prompt.variables)
        """
        logger.debug(
            "called for kind=%s, name=%s user=%s",
            self.kind,
            self.name,
            self.user_profile,
        )
        command = SmarterJournalCliCommands("describe")
        if self.plugin_meta is None:
            raise SAMPluginBrokerError(
                f"PluginMeta {self.name} not found",
                thing=self.kind,
                command=command,
            )

        if self.plugin is None:
            raise SAMPluginBrokerError(
                f"Plugin {self.name} not found",
                thing=self.kind,
                command=command,
            )
        if self.plugin_prompt_orm is None:
            raise SAMPluginBrokerError(
                f"PluginPrompt not found for {self.kind} {self.plugin_meta.name}",
                thing=self.kind,
                command=command,
            )
        provider = self.plugin_prompt_orm.provider
        system_role = self.plugin_prompt_orm.system_role
        if provider is None or system_role is None:
            raise SAMPluginBrokerError(
                f"PluginPrompt of {self.kind} {self.plugin_meta.name} has no provider or system role",
                thing=self.kind,
                command=command,
            )
        plugin_prompt = SAMPluginCommonSpecPrompt(
            provider=provider,
            systemRole=system_role,
            model=self.plugin_prompt_orm.model,
            temperature=self.plugin_prompt_orm.temperature,
            maxTokens=self.plugin_prompt_orm.max_completion_tokens,
        )
        return plugin_prompt

    def plugin_selector_orm2pydantic(self) -> SAMPluginCommonSpecSelector:
        """
        Convert plugin selector data from the Django ORM model format to the Pydantic manifest format.

        This method transforms the plugin selector data, typically retrieved as a dictionary from the Django ORM (`PluginSelector`), into a Pydantic model (`SAMPluginCommonSpecSelector`). It ensures the selector data is properly camel-cased and validated for use in manifest serialization and API responses.

        :return: The plugin selector data as a Pydantic model.
        :rtype: SAMPluginCommonSpecSelector

        :raises SAMPluginBrokerError:
            If the plugin selector, plugin metadata, or plugin instance is not found, or if conversion fails.

        .. error::
            Any error during conversion, such as missing selector data or invalid format, is wrapped and raised as :class:`SAMPluginBrokerError`.

        .. seealso::

            :class:`PluginSelector`
            :class:`SAMPluginCommonSpecSelector`
            :meth:`SAMPluginBaseBroker.plugin`
            :meth:`SAMPluginBaseBroker.plugin_meta`

        **Example usage**::

            selector = broker.plugin_selector_orm2pydantic()
            print(selector.type, selector.options)
        """
        command = SmarterJournalCliCommands("describe")
        logger.debug(
            "called for kind=%s, name=%s user=%s",
            self.kind,
            self.name,
            self.user_profile,
        )
        if self.plugin is None:
            raise SAMPluginBrokerError(
                f"Plugin {self.name} not found",
                thing=self.kind,
                command=command,
            )
        if self.plugin_meta is None:
            raise SAMPluginBrokerError(
                f"PluginMeta {self.name} not found",
                thing=self.kind,
                command=command,
            )
        try:
            plugin_selector_orm = PluginSelector.get_cached_selector_by_plugin(plugin=self.plugin_meta)
            if plugin_selector_orm is None:
                raise PluginSelector.DoesNotExist()
            plugin_selector_fields = model_to_dict(plugin_selector_orm)
            plugin_selector_dict = self.to_camel_case(plugin_selector_fields)
            if not isinstance(plugin_selector_dict, dict):
                raise SAMPluginBrokerError(
                    f"Model dump failed for {self.kind} {self.plugin.name}",
                    thing=self.kind,
                    command=command,
                )
            logger.debug(
                "PluginSelector %s %s",
                self.kind,
                plugin_selector_dict,
            )
            plugin_selector = SAMPluginCommonSpecSelector(**plugin_selector_dict)
            return plugin_selector
        except PluginSelector.DoesNotExist as e:
            raise SAMPluginBrokerError(
                f"{self.kind} PluginSelector does not exist for {self.plugin_meta.name}",
                thing=self.kind,
                command=command,
            ) from e
        except Exception as e:
            raise SAMPluginBrokerError(message=str(e), thing=self.kind, command=command) from e

    def cache_invalidations(self) -> None:
        """Invalidate relevant cache entries for the plugin metadata and data."""
        logger.debug("called.", prefix_format=logging.SmarterFormattedText.BOLD_DARK_BLUE)
        if self.plugin_meta:
            PluginMeta.get_cached_object(invalidate=True, pk=self.plugin_meta.id)  # type: ignore
        return super().cache_invalidations()

    def apply(self, request: HttpRequest, *args, **kwargs) -> Optional[SmarterJournaledJsonResponse]:
        """
        Apply the manifest to the Django ORM model and persist changes to the database.

        This method copies the manifest data to the corresponding Django ORM model and saves the model instance. Logging is performed to record the invocation and parameters.

        :param request: The HTTP request initiating the manifest application.
        :type request: HttpRequest
        :param args: Additional positional arguments passed to the method.
        :type args: tuple
        :param kwargs: Additional keyword arguments, typically including manifest data.
        :type kwargs: dict
        :return: Optionally returns a `SmarterJournaledJsonResponse` if the operation produces a journaled response, otherwise `None`.
        :rtype: Optional[SmarterJournaledJsonResponse]

        .. attention::

            - Any error during manifest application, such as validation failure or database error, will be logged and may raise a `SAMPluginBrokerError`.

        .. seealso::

            :meth:`AbstractBroker.apply`
            :class:`SmarterJournaledJsonResponse`
            :class:`SAMPluginBrokerError`

        **Example usage**::

            response = broker.apply(request, manifest_data=manifest_dict)
            if response:
                print(response.status, response.data)
        """
        logger.debug("called %s with args: %s, kwargs: %s", request, args, kwargs)

        if request.user != self.user:
            raise SAMBrokerError(
                message=f"This plugin is owned by {self.user_profile}",
                thing=self.kind,
                command=SmarterJournalCliCommands.APPLY,
            )
        return None

    def get(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return a JSON response with a list of SQL plugins for this account.

        This method queries the database for all SQL plugins associated with the current account,
        optionally filtered by name, and returns a structured JSON response containing their serialized
        representations. Each plugin is validated by round-tripping through the Pydantic model.

        :param request: The HTTP request object.
        :type request: "HttpRequest"
        :param args: Additional positional arguments (unused).
        :param kwargs: Additional keyword arguments, such as filter criteria (e.g., ``name``).
        :return: A `SmarterJournaledJsonResponse` containing a list of SQL plugin manifests and metadata.
        :rtype: SmarterJournaledJsonResponse

        **Example:**

        .. code-block:: python

            response = broker.get(request, name="my_plugin")
            print(response.data)

        :raises SAMPluginBrokerError:
            If a plugin cannot be serialized or validated
            during the retrieval process.

        .. seealso::
            :class:`PluginMeta`
            :class:`PluginSerializer`
            :class:`SAMSqlPlugin`
            :class:`SmarterJournaledJsonResponse`
            :class:`SmarterJournalCliCommands`
            :class:`SAMKeys`
            :class:`SAMMetadataKeys`
            :class:`SCLIResponseGet`
            :class:`SCLIResponseGetData`
        """
        command = SmarterJournalCliCommands(self.get.__name__)

        items: list[SmarterDictType] = []
        name = kwargs.get(SAMMetadataKeys.NAME.value)
        name = self.clean_cli_param(param=name, param_name="name", url=self.smarter_build_absolute_uri(request))

        # generate a QuerySet of PluginMeta objects that match our search criteria
        if name:
            plugins = self.plugin_meta_queryset().filter(user_profile__account=self.account, name=name)
        else:
            plugins = self.plugin_meta_queryset().filter(user_profile__account=self.account)
        if isinstance(self.user, User):
            # another user's private plugin is not listed.
            plugins = PluginMeta.restrict_readable(plugins, self.user)  # type: ignore[arg-type]
        plugins = self.filter_by_annotation_selector(plugins, kwargs)
        logger.debug(
            "found %s SqlPlugins for account %s",
            plugins.count(),
            self.account,
        )

        model_titles = self.get_model_titles(serializer=PluginSerializer())

        # iterate over the QuerySet and use a serializer to create a model dump for each LLMClient
        for plugin in plugins:
            try:
                model_dump = PluginSerializer(plugin).data
                camel_cased_model_dump = self.to_camel_case(model_dump)
                items.append(camel_cased_model_dump)

            except Exception as e:
                logger.error(
                    "failed to serialize %s %s",
                    self.kind,
                    plugin.name,
                    exc_info=True,
                )
                raise SAMPluginBrokerError(
                    f"Failed to serialize {self.kind} {plugin.name}", thing=self.kind, command=command
                ) from e
        data = {
            SAMKeys.APIVERSION.value: self.api_version,
            SAMKeys.KIND.value: self.kind,
            SAMMetadataKeys.NAME.value: name,
            SAMKeys.METADATA.value: {"count": len(items)},
            SCLIResponseGet.KWARGS.value: kwargs,
            SCLIResponseGet.DATA.value: {
                SCLIResponseGetData.TITLES.value: model_titles,
                SCLIResponseGetData.ITEMS.value: items,
            },
        }
        return self.json_response_ok(command=command, data=data)
