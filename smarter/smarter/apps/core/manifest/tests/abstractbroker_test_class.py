# pylint: disable=W0718
"""SAMTestBroker, the concrete broker with which the tests exercise the abstract ``AbstractBroker``."""

from typing import List, Optional, Type

from django.core import serializers
from django.forms.models import model_to_dict
from django.http import HttpRequest
from rest_framework.serializers import ModelSerializer

from smarter.apps.backoffice.llmtool.manifest.models.static_plugin.const import (
    MANIFEST_KIND,
)
from smarter.apps.backoffice.llmtool.manifest.models.static_plugin.model import (
    SAMStaticPlugin,
)
from smarter.apps.backoffice.llmtool.models import (
    PluginDataBase,
    PluginDataStatic,
    PluginMeta,
)
from smarter.apps.core.account.caching import get_cached_admin_user_for_account
from smarter.apps.core.account.models import User
from smarter.apps.core.identity.manifest.enum import SAMUserSpecKeys
from smarter.apps.core.journal.http import SmarterJournaledJsonResponse
from smarter.apps.core.manifest.broker import AbstractBroker, SAMDependency
from smarter.common.utils.decorators import camel_case
from smarter.lib import logging
from smarter.lib.manifest.broker import SAMBrokerError
from smarter.lib.manifest.enum import SAMKeys, SAMMetadataKeys
from smarter.lib.typing import SmarterDictType

logger = logging.getSmarterLogger(__name__)

MAX_RESULTS = 1000


class SAMUserBrokerError(SAMBrokerError):
    """
    The error that :class:`SAMTestBroker` raises when it has no manifest or user to convert.

    It is this module's own class, despite its name: the error of the real User broker is
    ``smarter.apps.core.identity.manifest.brokers.user.SAMUserBrokerError``.
    """

    @property
    def get_formatted_err_message(self):
        return "Smarter API User Manifest Broker Error"


class SAMTestBroker(AbstractBroker[PluginDataBase, PluginMeta]):
    """
    A minimal concrete broker, whose commands defer to :class:`~smarter.apps.core.manifest.broker.AbstractBroker`.

    ``AbstractBroker`` can't be instantiated, so its tests instantiate this class. The broker borrows the StaticPlugin's
    kind, manifest model and Django models. It implements the abstract properties and the conversions between the
    manifest and the ORM; its commands, e.g. :meth:`apply` and :meth:`get`, call the abstract class's own.
    """

    # override the base abstract manifest model with the User model
    # TODO: We shouldn't be using an implementation of the actual
    #           manifest model here. We should be using a test model.
    _manifest: Optional[SAMStaticPlugin] = None
    _pydantic_model: Type[SAMStaticPlugin] = SAMStaticPlugin
    _user: User
    _username: Optional[str] = None
    _orm_instance: Optional[PluginDataBase] = None
    _plugin_meta: Optional[PluginMeta] = None

    @property
    def username(self) -> Optional[str]:
        return self._username

    def apply(self, request, *args, **kwargs):
        """Not implemented: the abstract broker's apply() raises SAMBrokerNotImplementedError."""
        return super().apply(request, *args, **kwargs)

    def manifest_to_django_orm(self) -> SmarterDictType:
        """
        Return the manifest's spec as a dict with snake_case keys.

        :raises SAMUserBrokerError: If the broker has no manifest.
        """
        if self.manifest is None:
            raise SAMUserBrokerError("No manifest set for the broker")
        config_dump = self.manifest.spec.model_dump()
        config_dump = self.to_snake_case(config_dump)
        return config_dump  # type: ignore[return-value]

    @camel_case()
    def django_orm_to_manifest_dict(self) -> SmarterDictType:
        """
        Return a manifest dict, with camelCase keys, that describes the broker's user.

        :raises SAMUserBrokerError: If the broker has no user.
        """
        if not self.user:
            raise SAMUserBrokerError("No user set for the broker")
        user_dict = model_to_dict(self.user) if isinstance(self.user, User) else {}
        user_dict = self.to_camel_case(user_dict)
        user_dict.pop("id")  # type: ignore[union-attr]

        data = {
            SAMKeys.APIVERSION.value: self.api_version,
            SAMKeys.KIND.value: self.kind,
            SAMKeys.METADATA.value: {
                SAMMetadataKeys.NAME.value: self.user.username,
                SAMMetadataKeys.DESCRIPTION.value: self.user.username,
                SAMMetadataKeys.VERSION.value: "1.0.0",
                "username": self.user.username,
            },
            SAMKeys.SPEC.value: {
                SAMUserSpecKeys.CONFIG.value: user_dict,
            },
            SAMKeys.STATUS.value: {
                "dateJoined": self.user.date_joined.isoformat() if isinstance(self.user, User) else None,
            },
        }
        return data

    ###########################################################################
    # Smarter abstract property implementations
    ###########################################################################
    @property
    def SerializerClass(self) -> Type[ModelSerializer]:
        return ModelSerializer

    ORMMetaModelClass = PluginMeta
    """The Django ORM model that holds the resource's name and owner: :class:`PluginMeta`."""

    @property
    def ORMModelClass(self) -> Type[PluginDataStatic]:
        return PluginDataStatic

    @property
    def orm_instance(self) -> Optional[PluginDataBase]:
        """Return the plugin data of :attr:`plugin_meta`, or None if the database has none."""
        if self._orm_instance:
            return self._orm_instance

        try:
            logger.debug(
                "attempting to retrieve ORM instance %s for user=%s, name=%s",
                PluginDataBase.__name__,
                self.user,
                self.name,
            )
            instance = PluginDataBase.objects.get(plugin=self.plugin_meta)
            logger.debug(
                "retrieved ORM instance: %s",
                serializers.serialize("json", [instance]),
            )
            return instance
        except PluginDataBase.DoesNotExist:
            logger.warning(
                "ORM instance does not exist for account=%s, name=%s",
                self.account,
                self.name,
            )
            return None

    @property
    def plugin_meta(self) -> Optional[PluginMeta]:
        """
        Return the :class:`~smarter.apps.backoffice.llmtool.models.PluginMeta` with the broker's name and user profile.

        The row is cached after it is first found.

        :returns: The row, or None if the broker has no name or account, or no such row exists.
        """
        if self._plugin_meta:
            return self._plugin_meta
        if self.name and self.account:
            try:
                self._plugin_meta = PluginMeta.objects.get(user_profile=self.user_profile, name=self.name)
            except PluginMeta.DoesNotExist:
                logger.warning(
                    "PluginMeta does not exist for name %s and account %s",
                    self.name,
                    self.account,
                )
        return self._plugin_meta

    @plugin_meta.setter
    def plugin_meta(self, value: PluginMeta) -> None:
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
        self.user_profile = value.user_profile
        self.user = get_cached_admin_user_for_account(account=value.user_profile.account)

    @property
    def formatted_class_name(self) -> str:
        """Return the class's module, name and instance id, formatted for log messages."""
        class_name = f"{__name__}.{self.__class__.__name__}()[{id(self)}]"
        return self.formatted_text(class_name)

    @property
    def kind(self) -> str:
        # TODO: WE SHOULD NOT BE USING AN ACTUAL KIND HERE. WE NEED A
        #           TEST KIND FOR THE TESTS.
        return MANIFEST_KIND

    @property
    def manifest(self) -> Optional[SAMStaticPlugin]:
        """
        Return the manifest as a ``SAMStaticPlugin``, which is built from the manifest data on first use.

        :returns: The model, or None if the broker has no manifest data.
        """
        if self._manifest:
            return self._manifest
        if self.manifest_data is not None:
            self._manifest = SAMStaticPlugin.model_validate(self.manifest_sections)
        return self._manifest

    ###########################################################################
    # Smarter manifest abstract method implementations
    ###########################################################################

    def prompt(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        return super().prompt(request=request, kwargs=kwargs)

    def describe(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        return super().describe(request=request, kwargs=kwargs)

    def dependencies(self) -> List[SAMDependency]:
        return []

    def delete(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        return super().delete(request=request, kwargs=kwargs)

    def deploy(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        return super().deploy(request=request, kwargs=kwargs)

    def example_manifest(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        return super().example_manifest(request=request, kwargs=kwargs)

    def get(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        return super().get(request=request, kwargs=kwargs)

    def logs(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        return super().logs(request=request, kwargs=kwargs)

    def undeploy(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        return super().undeploy(request=request, kwargs=kwargs)
