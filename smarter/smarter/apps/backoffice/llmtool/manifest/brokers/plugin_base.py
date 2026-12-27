# pylint: disable=W0718,C0302
"""
The base class of the brokers of every kind of plugin.

A plugin has rows in several tables. :class:`SAMPluginBaseBroker` finds them, converts those that every kind has into
sections of a manifest, and carries out the parts of the cli's commands that don't depend on the kind. The subclass of
each kind adds the kind's own data.
"""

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
    The base class of the brokers of the kinds of plugin.

    It provides:

    - the lookup of a plugin by name: the user's own first, then the account admin's, then the Smarter admin's;
    - the conversion of the plugin's metadata, prompt settings, selector and status from the database to the manifest;
    - the ``get`` command, and the common parts of ``apply`` and ``delete``;
    - what the plugin uses, and what uses it, for the dependency checks.

    A subclass sets ``plugin_class``, and implements :attr:`plugin_data` and the conversion of its own data.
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
        """Reset the broker's plugin, metadata, prompt settings, status and manifest, so that they are read again."""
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
        """Return the class name, formatted for the log."""
        class_name = f"{__name__}.{SAMPluginBaseBroker.__name__}[{id(self)}]"
        return self.formatted_text(class_name)

    @property
    def orm_instance(self) -> Optional[PluginDataBase]:
        """
        Return the Django ORM model instance for the broker.

        :returns: The Django ORM model instance for the broker.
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
        Return whether the broker has a manifest, or an existing plugin, to work on.

        :returns: True if it does. The signal ``broker_ready`` is then sent.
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
        Return the plugin, creating it on first use from the client's manifest, or else from the plugin's metadata.

        :returns: The plugin, an instance of its kind's class, or None if it cannot be created.
        :raises SAMBrokerError: If the broker has no user, or no user profile.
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
        :returns: The LLMClients that list the plugin in their ``spec.plugins``, and the Catalogs whose
            ``spec.source.plugin`` finds it.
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
        :returns: Its Provider, Connection, FileStore and Secrets, of those that it has.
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
        """
        Return the plugin's PluginMeta, which the resources that use the plugin refer to.

        :returns: The PluginMeta, or None if the plugin does not exist.
        """
        return self.plugin_meta

    @memoized_dependencies
    def dependencies(self) -> List[SAMDependency]:
        """Return brokers for the LLMClients that use this plugin.

        :returns: A broker for each LLMClient that lists this plugin in its ``spec.plugins``.
        """
        return self.dependency_brokers_for(self.plugin_meta)

    @property
    def plugin_meta(self) -> Optional[PluginMeta]:
        """
        Return the plugin's metadata, or None if there is no such plugin that the user may read.

        The account's plugins, and those shared with the user, are found by name. The getter never creates a row:
        ``apply`` creates a new plugin, with its selector, prompt settings and data, in one transaction.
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
        Reset the plugin, its metadata, prompt settings and status, and act for the account of another plugin's owner.

        :param value: The other plugin's metadata, or None to only reset them.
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
        Return the plugin's data model, e.g. its PluginDataSql.

        Subclasses implement it.

        :raises NotImplementedError: Always, in this base class.
        """
        raise NotImplementedError("plugin_data property must be implemented in the subclass of SAMPluginBaseBroker")

    @property
    def SerializerClass(self) -> Type[PluginSerializer]:
        """Return the serializer of the ``get`` command, ``PluginSerializer``."""
        return PluginSerializer

    # --------------------------------------------------------------------------
    # ORM to Pydantic conversion methods
    # --------------------------------------------------------------------------
    def plugin_status_pydantic(self) -> Optional[SAMPluginCommonStatus]:
        """
        Return the manifest's ``status``: the account, its admin's username, the record locator, and the dates.

        :returns: The status, or None if the plugin does not exist.
        :raises SAMPluginBrokerError: If the account has no admin user.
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
        Convert the plugin's PluginMeta into the manifest's ``metadata``.

        :returns: The metadata.
        :raises SAMPluginBrokerError: If the plugin does not exist, or its metadata cannot be converted.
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
        Convert the plugin's data into a section of the manifest.

        The brokers of SQL and API plugins override it.

        :returns: The data.
        :raises SAMPluginBrokerError: If the plugin or its data does not exist, or cannot be converted.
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

        # The row's parameters are a JSON Schema, whose properties are a dict:
        #
        #   {"properties": {"unit": {"type": "string"}}, "required": ["unit"]}
        #
        # The manifest's are a list, each with its name, and whether it is required:
        #
        #   [{"name": "unit", "type": "string", "required": true}]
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
        Return the plugin's prompt settings, from the cache or the database.

        :returns: The settings, or None if the plugin, or its settings, does not exist.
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
        Convert the plugin's prompt settings into the manifest's ``spec.prompt``.

        :returns: The prompt settings.
        :raises SAMPluginBrokerError: If the plugin or its settings do not exist, or cannot be converted.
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
        Convert the plugin's selector into the manifest's ``spec.selector``.

        :returns: The selector.
        :raises SAMPluginBrokerError: If the plugin or its selector does not exist, or cannot be converted.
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
        """Clear the cached copies of the plugin's metadata, and those that every broker clears."""
        logger.debug("called.", prefix_format=logging.SmarterFormattedText.BOLD_DARK_BLUE)
        if self.plugin_meta:
            PluginMeta.get_cached_object(invalidate=True, pk=self.plugin_meta.id)  # type: ignore
        return super().cache_invalidations()

    def apply(self, request: HttpRequest, *args, **kwargs) -> Optional[SmarterJournaledJsonResponse]:
        """
        Check that the requesting user is the broker's user.

        The broker of each kind of plugin creates or updates the plugin itself.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: None.
        :raises SAMBrokerError: If the plugin belongs to another user.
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
        Return the account's plugins of this broker's kind that the user may read.

        :param request: The request.
        :param args: Unused.
        :param kwargs: The command's options: ``name``, to return one, and an annotation selector.
        :returns: The plugins, with the titles of their columns.
        :raises SAMPluginBrokerError: If a plugin cannot be serialized.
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
