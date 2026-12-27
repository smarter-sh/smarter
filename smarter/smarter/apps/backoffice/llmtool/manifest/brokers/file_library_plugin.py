# pylint: disable=W0718,C0302
"""The broker of the kind FileLibraryPlugin, which applies and describes its manifests (ADR-040)."""

from typing import Optional, Type

from django.http import HttpRequest
from smarter_types import SAMPluginClasses

from smarter.apps.backoffice.llmtool.manifest.models.file_library_plugin.const import (
    MANIFEST_KIND,
)
from smarter.apps.backoffice.llmtool.manifest.models.file_library_plugin.model import (
    SAMFileLibraryPlugin,
)
from smarter.apps.backoffice.llmtool.manifest.models.file_library_plugin.spec import (
    FileLibraryData,
    SAMFileLibraryPluginSpec,
)
from smarter.apps.backoffice.llmtool.manifest.models.file_library_plugin.status import (
    SAMFileLibraryPluginStatus,
)
from smarter.apps.backoffice.llmtool.models import (
    PluginDataFileLibrary,
    PluginMeta,
)
from smarter.apps.backoffice.llmtool.plugin.file.drives import cloud_drive
from smarter.apps.backoffice.llmtool.plugin.file.file_library import (
    FileLibraryPlugin,
)
from smarter.apps.backoffice.llmtool.signals import broker_ready
from smarter.apps.core.infrastructure.services import infrastructure
from smarter.apps.core.journal.enum import SmarterJournalCliCommands
from smarter.apps.core.journal.http import SmarterJournaledJsonResponse
from smarter.lib import json, logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.manifest.broker import (
    SAMBrokerError,
    SAMBrokerNotFoundError,
    SAMBrokerNotImplementedError,
    SAMBrokerNotReadyError,
)
from smarter.lib.typing import SmarterDictType

from . import SAMPluginBrokerError
from .plugin_base import SAMPluginBaseBroker

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PLUGIN_LOGGING])


class SAMFileLibraryPluginBroker(SAMPluginBaseBroker):
    """
    Broker for Smarter API FileLibraryPlugin manifests.

    This class is responsible for loading, validating, and parsing Smarter API YAML FileLibraryPlugin manifests,
    and initializing the corresponding Pydantic model. It provides generic services for FileLibraryPlugins,
    such as instantiation, creation, update, and deletion.

    A FileLibraryPlugin shows the LLM's readers files from the operator's own S3 bucket, through
    links to Smarter. ``spec.fileLibraryData`` names the bucket, the IAM role through which Smarter
    reads it, the filters and the selection rule. A CloudFront private key is referred to by the name of its
    Smarter Secret.

    **Responsibilities:**

      - Load and validate FileLibraryPlugin manifests.
      - Parse manifest data and initialize the `SAMFileLibraryPlugin` Pydantic model.
      - Manage plugin lifecycle: create, update, delete, and describe.
      - Interface with Django ORM models for plugin metadata, prompt, selector, and file library data.

    **Parameters:**

      - `manifest`: The manifest, as a Pydantic model or a dict (must match the expected manifest kind).
      - `plugin_meta`: Django ORM model for plugin metadata.
      - `plugin_data`: Django ORM model for file library plugin data.
      - `user_profile`: User profile associated with the plugin.
      - `name`: Plugin name.

    **Example Manifest Response:**

    .. code-block:: json

        {
            "apiVersion": "smarter.sh/v1",
            "kind": "Plugin",
            "metadata": {
                "name": "cli_test_plugin",
                "description": "...",
                "version": "0.2.0",
                "tags": [],
                "annotations": null,
                "pluginClass": "filelibrary"
            },
            "spec": {
                "prompt": { },
                "selector": { },
                "fileLibraryData": { }
            },
            "status": {
                "created": "2025-06-24T21:38:36.368058+00:00",
                "modified": "2025-06-24T21:38:36.434526+00:00"
            }
        }

    .. seealso::

        - `SAMPluginBaseBroker` for base broker functionality.
        - `SAMFileLibraryPlugin` for the manifest model.
        - Django ORM models: `PluginMeta`, `PluginDataFileLibrary`, `PluginPrompt`, `PluginSelector`.
    """

    # override the base abstract manifest model with the FileLibraryPlugin model
    plugin_class = SAMPluginClasses.FILE_LIBRARY.value
    _manifest: Optional[SAMFileLibraryPlugin] = None
    _pydantic_model: Type[SAMFileLibraryPlugin] = SAMFileLibraryPlugin
    _plugin_data: Optional[PluginDataFileLibrary] = None
    _plugin: Optional[FileLibraryPlugin] = None
    _plugin_file_library_spec_data: Optional[FileLibraryData] = None
    _plugin_file_library_spec: Optional[SAMFileLibraryPluginSpec] = None

    def __init__(self, *args, **kwargs):
        """
        Initialize the SAMFileLibraryPluginBroker instance.

        This constructor initializes the broker by calling the parent class's
        constructor, which will attempt to bootstrap the class instance
        with any combination of raw manifest data (in JSON or YAML format),
        a manifest dict, or existing Django ORM models. If a manifest
        is provided and its kind matches the expected kind for this broker,
        the manifest is initialized from it.

        This class can bootstrap itself in any of the following ways:

        - request.body (yaml or json string)
        - name + account (determined via authentication of the request object)
        - manifest dict
        - manifest instance
        - filepath to a manifest file

        If raw manifest data is provided, whether as a string or a dictionary,
        the base class constructor only goes as
        far as keeping it as manifest data. The actual manifest model initialization
        is deferred to this constructor.

        :param args: Positional arguments passed to the parent constructor.
        :param kwargs: Keyword arguments passed to the parent constructor.

        **Example:**

        .. code-block:: python

            broker = SAMFileLibraryPluginBroker(manifest=data, plugin_meta=plugin_meta)
        .. seealso::
            - `SAMPluginBaseBroker.__init__`
        """
        super().__init__(*args, **kwargs)
        self.init_manifest_from_data(SAMFileLibraryPlugin)
        logger.debug(
            "broker for %s %s is %s.",
            self.kind,
            self.name,
            self.ready_state,
        )

    def plugin_init(self):
        """
        Initialize the SAMFileLibraryPluginBroker instance.

        This method initializes the broker by calling the parent class's `init` method.
        It sets up any necessary state or configurations required for handling FileLibraryPlugin manifests.

        :return: None

        **Example:**

        .. code-block:: python

            broker = SAMFileLibraryPluginBroker()
            broker.init()

        .. seealso::

            - `SAMPluginBaseBroker.init`
        """
        super().plugin_init()
        self._manifest = None
        self._plugin_data = None
        self._plugin = None
        self._plugin_file_library_spec_data = None
        self._plugin_file_library_spec = None

    ###########################################################################
    # Smarter abstract property implementations
    ###########################################################################
    @property
    def formatted_class_name(self) -> str:
        """
        Returns a formatted class name for logging.

        This property provides a human-readable class name string, combining the parent class name
        (from `super().formatted_class_name`) with the current class name. This is useful for
        log messages, debugging, and tracing execution in complex broker hierarchies.

        :return: Formatted class name string, e.g. ``BaseBroker.SAMFileLibraryPluginBroker()``
        :rtype: str

        **Example:**

        .. code-block:: python

            broker = SAMFileLibraryPluginBroker()
            print(broker.formatted_class_name)
            # Output: BaseBroker.SAMFileLibraryPluginBroker()

        .. seealso::
            - `SAMPluginBaseBroker.formatted_class_name`
        """
        class_name = f"{SAMFileLibraryPluginBroker.__name__}[{id(self)}]"
        return self.formatted_text(class_name)

    @property
    def kind(self) -> str:
        """
        Returns the manifest kind for this broker.

        This property provides the manifest kind string, which is used to identify the type of plugin manifest
        handled by this broker. For file library plugins, this is typically set to ``MANIFEST_KIND``.

        :return: Manifest kind string (e.g. ``"Plugin"``)
        :rtype: str

        **Example:**

        .. code-block:: python

            broker = SAMFileLibraryPluginBroker()
            print(broker.kind)
            # Output: "Plugin"

        .. seealso::

            - `MANIFEST_KIND` constant in `smarter.apps.backoffice.llmtool.manifest.models.file_library_plugin.const`
            - `SAMFileLibraryPluginBroker.manifest`
        """
        return MANIFEST_KIND

    @property
    def ORMModelClass(self) -> Type[PluginDataFileLibrary]:
        """
        Returns the Django ORM model class for file library plugin data.

        This property provides the Django ORM model class that represents the file library plugin data
        associated with this broker. It is used for database operations related to file library plugin data.

        :return: Django ORM model class for file library plugin data.
        :rtype: Type[PluginDataFileLibrary]

        **Example:**

        .. code-block:: python

            broker = SAMFileLibraryPluginBroker()
            ORMModelClass = broker.ORMModelClass
            print(ORMModelClass.__name__)
            # Output: "PluginDataFileLibrary"
        .. seealso::
            - `PluginDataFileLibrary` Django ORM model.
            - `SAMFileLibraryPluginBroker.plugin_data`
        """
        return PluginDataFileLibrary

    @property
    def SAMModelClass(self) -> Type[SAMFileLibraryPlugin]:
        """
        Return the Pydantic model class for the broker.

        :return: The Pydantic model class definition for the broker.
        :rtype: Type[SAMFileLibraryPlugin]
        """
        return SAMFileLibraryPlugin

    @property
    def manifest(self) -> Optional[SAMFileLibraryPlugin]:
        """
        Returns the manifest for the file library plugin as a Pydantic model instance.

        This can be initialized any of three ways:
        1. If already from the constructor, return the cached manifest.
        2. If the plugin metadata exists, build the manifest from the Django ORM models.
        3. If manifest data is provided, build the manifest from it.

        This property initializes and returns a `SAMFileLibraryPlugin` object, representing the full manifest for an file library plugin.
        The manifest is built using data from the client's manifest data, including API version, kind, metadata, and specification.
        Child models (such as metadata and spec) are automatically initialized by Pydantic using the provided data.

        :return: The initialized file library plugin manifest as a Pydantic model, or None if not available.
        :rtype: Optional[SAMFileLibraryPlugin]

        **Example:**

        .. code-block:: python

            broker = SAMFileLibraryPluginBroker()
            manifest = broker.manifest
            if manifest:
                print(manifest.model_dump_json())

        .. seealso::

            - `SAMFileLibraryPlugin`
            - `SAMPluginCommonMetadata`
            - `SAMFileLibraryPluginSpec`
        """
        if self._manifest:
            if not isinstance(self._manifest, SAMFileLibraryPlugin):
                raise SAMPluginBrokerError(
                    f"Invalid manifest type for {self.kind} broker: {type(self._manifest)}",
                    thing=self.kind,
                )
            return self._manifest

        # 1.) prioritize the client's manifest data if available. if it was provided
        #     in the request body then this is the authoritative source.
        if self.manifest_data is not None:
            self._manifest = SAMFileLibraryPlugin.model_validate(self.manifest_sections)
            logger.debug("initialized from manifest data for %s %s", self.kind, self.name)
            return self._manifest

        # 2.) next, (and only if there is no manifest data) try to initialize
        #     from existing ORM model if available
        elif self.plugin_meta:
            logger.debug(
                "building from ORM models for %s %s",
                self.kind,
                self.plugin_meta.name,
            )
            metadata = self.plugin_metadata_orm2pydantic()
            data = self.plugin_file_library_spec_data_orm2pydantic()
            if not data:
                raise SAMPluginBrokerError(
                    f"{self.formatted_class_name} manifest() failed to build data for {self.kind} {self.plugin_meta.name}",
                    thing=self.kind,
                )
            spec = self.plugin_file_library_spec_orm2pydantic()
            if not spec:
                raise SAMPluginBrokerError(
                    f"{self.formatted_class_name} manifest() failed to build spec for {self.kind} {self.plugin_meta.name}",
                    thing=self.kind,
                )
            status = self.plugin_status_pydantic()

            # initialize the SAMFileLibraryPlugin manifest with child models
            self._manifest = SAMFileLibraryPlugin(
                apiVersion=self.api_version,
                kind=self.kind,
                metadata=metadata,
                spec=spec,
                status=status,
            )
            logger.debug(
                "initialized from ORM models for %s %s",
                self.kind,
                self.plugin_meta.name,
            )
            return self._manifest
        else:
            logger.debug("could not be initialized")
        return self._manifest

    @property
    def plugin(self) -> Optional[FileLibraryPlugin]:
        """
        Returns the `FileLibraryPlugin` instance managed by this broker.

        This property lazily initializes and returns a `FileLibraryPlugin` object, using the current plugin metadata,
        user profile, manifest, and name. If the plugin has already been initialized, the cached instance is returned.

        :return: The managed `FileLibraryPlugin` instance, or None if initialization fails.
        :rtype: Optional[FileLibraryPlugin]

        **Example:**

        .. code-block:: python

            broker = SAMFileLibraryPluginBroker()
            plugin = broker.plugin
            if plugin:
                print(plugin.name)

        .. seealso::

            - `FileLibraryPlugin`
            - `SAMFileLibraryPluginBroker.manifest`
            - `SAMFileLibraryPluginBroker.plugin_meta`
        """
        if self._plugin:
            return self._plugin
        self._plugin = FileLibraryPlugin(
            plugin_meta=self.plugin_meta,
            user_profile=self.user_profile,
            manifest=self._manifest,
            name=self.name,
        )
        return self._plugin

    @property
    def plugin_data(self) -> Optional[PluginDataFileLibrary]:
        """
        Returns the `PluginDataFileLibrary` object for this broker.

        This property retrieves the file library plugin data from the database, using the associated `plugin_meta`.
        If the data has already been loaded, the cached instance is returned. If `plugin_meta` is not set,
        this property returns None.

        :return: The `PluginDataFileLibrary` instance for this plugin, or None if not available.
        :rtype: Optional[PluginDataFileLibrary]

        **Example:**

        .. code-block:: python

            broker = SAMFileLibraryPluginBroker()
            data = broker.plugin_data
            if data:
                print(data.bucket)

        :raises SAMPluginBrokerError:
            If there is an error retrieving the plugin data from the database.

        .. seealso::

            - `PluginDataFileLibrary`
            - `SAMFileLibraryPluginBroker.plugin_meta`
        """
        if self._plugin_data:
            return self._plugin_data

        if self.plugin_meta is None:
            return None

        try:
            self._plugin_data = PluginDataFileLibrary.get_cached_data_by_plugin(plugin=self.plugin_meta)
            logger.debug(
                "PluginDataFileLibrary object retrieved for %s %s",
                self.kind,
                self.plugin_meta.name,
            )
        except PluginDataFileLibrary.DoesNotExist:
            logger.warning(
                "PluginDataFileLibrary object does not exist for %s %s",
                self.kind,
                self.plugin_meta.name,
            )
        return self._plugin_data

    @property
    def ready(self) -> bool:
        """
        Check if the broker is ready for operations.

        This property determines whether the broker has been properly initialized and is ready to perform operations such as applying manifests or querying connections. It checks the presence of the manifest and connection properties.

        :return: True if the broker is ready, False otherwise.
        :rtype: bool

        .. seealso::

            :meth:`SAMApiConnectionBroker.manifest`
            :meth:`SAMApiConnectionBroker.connection`

        **Example usage**::
            if broker.ready:
                print("Broker is ready for operations.")
        """
        if not super().ready:
            logger.debug("returning False because SAMPluginBaseBroker is not ready")
            return False
        if self._manifest or self._plugin:
            logger.debug(
                "returning True because manifest %s and/or plugin %s has been initialized",
                self._manifest,
                self._plugin,
            )
            self.send_broker_ready(broker_ready)
            return True
        logger.debug(
            "returning False because neither manifest nor plugin could be initialized",
        )
        return False

    def plugin_status_pydantic(self) -> Optional[SAMFileLibraryPluginStatus]:  # type: ignore[override]
        """
        Get the plugin status as a Pydantic model, with what the operator needs to give Smarter access to the files.

        For a bucket of the operator's, that is the external id that Smarter generated for the plugin, and the
        platform's own AWS account. For a cloud drive, see :meth:`drive_status`.

        :return: The status, or None if the plugin doesn't exist yet.
        :rtype: Optional[SAMFileLibraryPluginStatus]
        """
        common = super().plugin_status_pydantic()
        if common is None:
            return None
        plugin_data = self.plugin_data
        if plugin_data is not None and plugin_data.uses_drive:
            drive_fields = self.drive_status(plugin_data)
            status = SAMFileLibraryPluginStatus(**common.model_dump(), **drive_fields)
            return status
        external_id = plugin_data.external_id if plugin_data else None
        # the account that the operator's role trusts: the platform's own, as its AWS credentials report it.
        platform_account_id = infrastructure.provider.account_id
        status = SAMFileLibraryPluginStatus(
            **common.model_dump(),
            externalId=external_id,
            platformAccountId=platform_account_id,
        )
        return status

    def drive_status(self, plugin_data: PluginDataFileLibrary) -> SmarterDictType:
        """
        Return the status fields of a cloud drive's plugin.

        A drive that signs in with OAuth reports whether the plugin is authorized, read fresh from the database, the
        url that authorizes it, and the redirect url to register with the OAuth app. Google Drive reports the service
        account's email address, with which the folder is shared.

        :param plugin_data: The plugin's configuration.
        :returns: The fields, by their names in the status.
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.backoffice.llmtool.views.drive_oauth import (
            authorize_url,
            callback_url,
        )

        fields: SmarterDictType = {}
        drive = cloud_drive(plugin_data)
        if drive.authorizes_with_oauth:
            fresh = PluginDataFileLibrary.objects.filter(pk=plugin_data.pk).first()
            source_of_truth = fresh if fresh is not None else plugin_data
            fields["authorized"] = source_of_truth.authorized
            fields["authorizeUrl"] = authorize_url(plugin_data.plugin)
            fields["redirectUrl"] = callback_url()
        fields["serviceAccountEmail"] = drive.service_account_email()
        return fields

    def plugin_file_library_spec_data_orm2pydantic(self) -> Optional[FileLibraryData]:
        """
        Convert plugin file library data from the Django ORM model format to the Pydantic manifest format.

        A CloudFront private key is rendered as the name of its Secret, never its value.

        :return: The file library plugin data as a Pydantic model, or None if not available.
        :rtype: Optional[FileLibraryData]

        **Example:**

        .. code-block:: python

            broker = SAMFileLibraryPluginBroker()
            file_library_data = broker.plugin_file_library_spec_data_orm2pydantic()
            print(file_library_data.model_dump_json())

        .. seealso::

            - `PluginDataFileLibrary`
            - `PluginDataFileLibrary.manifest_data`
            - `FileLibraryData`
        """
        if self._plugin_file_library_spec_data:
            return self._plugin_file_library_spec_data
        if not self.plugin_meta:
            return None
        if not self.plugin_data:
            return None
        self._plugin_file_library_spec_data = FileLibraryData(**self.plugin_data.manifest_data())
        return self._plugin_file_library_spec_data

    def plugin_file_library_spec_orm2pydantic(self) -> Optional[SAMFileLibraryPluginSpec]:
        """
        Convert the file library plugin specification from the Django ORM model format to the Pydantic manifest format.

        This method constructs a `SAMFileLibraryPluginSpec` Pydantic model using the prompt, selector,
        and file library data associated with the current `plugin_meta`. It retrieves each component
        using their respective ORM-to-Pydantic conversion methods.

        :return: The file library plugin specification as a Pydantic model.
        :rtype: SAMFileLibraryPluginSpec

        **Example:**

        .. code-block:: python

            broker = SAMFileLibraryPluginBroker()
            file_library_spec = broker.plugin_file_library_spec_orm2pydantic()
            print(file_library_spec.model_dump_json())

        :raises SAMPluginBrokerError:
            If there is an error retrieving or converting any component of the plugin specification.

        .. seealso::

            - `SAMFileLibraryPluginSpec`
            - `SAMPluginCommonSpecPrompt`
            - `SAMPluginCommonSpecSelector`
            - `FileLibraryData`
        """
        if self._plugin_file_library_spec:
            return self._plugin_file_library_spec
        if not self.plugin_meta:
            return None
        prompt = self.plugin_prompt_orm2pydantic()
        selector = self.plugin_selector_orm2pydantic()
        data = self.plugin_file_library_spec_data_orm2pydantic()
        if not data:
            raise SAMPluginBrokerError(
                f"{self.formatted_class_name} plugin_file_library_spec_orm2pydantic() failed to build data for {self.kind} {self.plugin_meta.name}",
                thing=self.kind,
            )
        self._plugin_file_library_spec = SAMFileLibraryPluginSpec(
            sharing=self.plugin_meta.sharing,  # type: ignore[arg-type]
            prompt=prompt,
            selector=selector,
            fileLibraryData=data,
        )
        return self._plugin_file_library_spec

    ###########################################################################
    # Smarter manifest abstract method implementations
    ###########################################################################
    def cache_invalidations(self) -> None:
        """Invalidate any relevant caches when the manifest or plugin data changes."""
        logger.debug("called.", prefix_format=logging.SmarterFormattedText.BOLD_DARK_BLUE)
        PluginDataFileLibrary.get_cached_object(invalidate=True, plugin=self.plugin_meta)  # type: ignore
        return super().cache_invalidations()

    def example_manifest(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return an example manifest for an file library plugin.

        This method generates and returns a sample manifest structure for an file library plugin, using
        `FileLibraryPlugin.example_manifest`. The response is wrapped in a `SmarterJournaledJsonResponse`
        for consistent API output.

        :param request: Django HTTP request object.
        :type request: HttpRequest
        :param args: Additional positional arguments.
        :param kwargs: Additional keyword arguments passed to the manifest generator.
        :return: JSON response containing the example manifest.
        :rtype: SmarterJournaledJsonResponse

        **Example:**

        .. code-block:: python

            response = broker.example_manifest(request, foo="bar")
            print(response.data)

        .. seealso::

            - `FileLibraryPlugin.example_manifest`
            - `SmarterJournaledJsonResponse`
            - `SmarterJournalCliCommands`
        """
        logger.debug(
            "called for %s %s %s",
            self.kind,
            self.name,
            self.user_profile,
        )
        command = SmarterJournalCliCommands(self.example_manifest.__name__)

        example_manifest = SAMFileLibraryPlugin(**FileLibraryPlugin.example_manifest())  # type: ignore[arg-type]
        return self.json_response_ok(command=command, data=example_manifest.model_dump())

    def describe(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Serialize and return the manifest for an file library plugin as a JSON response.

        This method collects and validates all required components of an file library plugin manifest, including metadata,
        prompt configuration, selector criteria, and file library data. It ensures that all plugin objects are present and
        ready, and provides informative error responses if any required component is missing or invalid.

        The returned manifest contains the following top-level fields:

        - ``apiVersion``: Manifest API version string.
        - ``kind``: Manifest kind (usually "Plugin").
        - ``metadata``: Plugin metadata (name, description, version, tags, annotations, plugin class).
        - ``spec``: Specification details (prompt configuration, selector criteria, file library plugin data).
        - ``status``: Creation and last modification timestamps.

        Example response:

        .. code-block:: json

           {
               "apiVersion": "smarter.sh/v1",
               "kind": "Plugin",
               "metadata": {
                   "name": "cli_test_plugin",
                   "description": "...",
                   "version": "0.2.0",
                   "tags": [],
                   "annotations": null,
                   "pluginClass": "filelibrary"
               },
               "spec": {
                   "prompt": {  },
                   "selector": {  },
                   "fileLibraryData": {  }
               },
               "status": {
                   "created": "2025-06-24T21:38:36.368058+00:00",
                   "modified": "2025-06-24T21:38:36.434526+00:00"
               }
           }

        Error handling:
            - If manifest is not set, a ``SAMPluginBrokerError`` is raised.

        Returns
        -------
        SmarterJournaledJsonResponse
            JSON response containing the plugin manifest or error details.
        """
        logger.debug(
            "called for %s %s %s",
            self.kind,
            self.name,
            self.user_profile,
        )
        command = SmarterJournalCliCommands(self.describe.__name__)

        if not self.manifest:
            raise SAMBrokerNotFoundError(f"{self.kind} {self.name} not found", thing=self.kind, command=command)

        data = json.loads(self.manifest.model_dump_json())
        return self.json_response_ok(command=command, data=data)

    def apply(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Apply the manifest to the database.

        This method copies the manifest data to the Django ORM model and saves it to the database.
        It first ensures the manifest is loaded and validated by calling the base class's `apply` method.
        If the plugin or its metadata is not properly initialized, an error is raised.

        :param request: Django HTTP request object.
        :type request: HttpRequest
        :param args: Additional positional arguments.
        :param kwargs: Additional keyword arguments for manifest application.
        :return: JSON response indicating success or error details.
        :rtype: SmarterJournaledJsonResponse

        **Example:**

        .. code-block:: python

            response = broker.apply(request, name="cli_test_plugin")
            print(response.data)

        :raises SAMPluginBrokerError:
            If the plugin or plugin metadata is not initialized
        :raises SAMBrokerNotReadyError:
            If the plugin is not ready after creation

        .. seealso::

            - `SAMPluginBaseBroker.apply`
            - `FileLibraryPlugin.create`
            - `FileLibraryPlugin.save`
            - `SmarterJournaledJsonResponse`
        """
        logger.debug("called for %s %s %s", self.kind, self.name, self.user_profile)
        command = SmarterJournalCliCommands(self.apply.__name__)

        if not self.user:
            raise SAMBrokerError(
                message="User not authenticated. Cannot apply file library plugin.",
                thing=self.kind,
                command=SmarterJournalCliCommands.APPLY,
            )
        self.verify_ownership(self.plugin_meta_in_account(), command)

        if not self.plugin:
            raise SAMPluginBrokerError(
                f"{self.formatted_class_name} {self.kind} plugin not initialized. Cannot apply",
                thing=self.kind,
                command=command,
            )
        if self.plugin.ready:
            # the Plugin class was initialized with enough data to bring
            # itself to a ready state, meaning that no create/save is needed.
            return self.json_response_ok(command=command, data=self.command_result())

        if not isinstance(self.plugin, FileLibraryPlugin):
            raise SAMPluginBrokerError(
                f"{self.formatted_class_name} {self.kind} plugin not initialized. Cannot apply",
                thing=self.kind,
                command=command,
            )
        if not isinstance(self.plugin_meta, PluginMeta):
            raise SAMPluginBrokerError(
                f"{self.formatted_class_name} {self.kind} plugin_meta not initialized. Cannot apply",
                thing=self.kind,
                command=command,
            )

        # an error, e.g. a manifest's mistake, is raised to the cli view, which answers it with its own
        # status: 400 for a validation error, 404 for a missing resource, 500 for a bug (#1187).
        # a plugin constructed with a manifest has already written itself.
        if not self.plugin.persisted:
            self.plugin.create()

        if self.plugin.ready:
            # create() wrote every row of the plugin, so there is nothing left to save.
            self.cache_invalidations()
            return self.json_response_ok(command=command, data=self.command_result())
        try:
            raise SAMBrokerNotReadyError(
                f"{self.formatted_class_name} {self.plugin_meta.name} not ready", thing=self.kind, command=command
            )
        except SAMBrokerNotReadyError as err:
            logger.error(
                "failed to save %s %s",
                self.kind,
                self.plugin_meta.name,
                exc_info=True,
            )
            return self.json_response_err(command=command, e=err)

    def prompt(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Prompt with the file library plugin (not implemented).

        :raises SAMBrokerNotImplementedError:
            Always raised to indicate that this method is not implemented.

        :param request: The HTTP request object.
        :type request: HttpRequest
        :param args: Additional positional arguments.
        :param kwargs: Additional keyword arguments.
        :return: JSON response indicating error.
        :rtype: SmarterJournaledJsonResponse
        """
        logger.debug("called for %s %s %s", self.kind, self.name, self.user_profile)
        super().prompt(request, kwargs)
        command = SmarterJournalCliCommands(self.prompt.__name__)
        raise SAMBrokerNotImplementedError(message="prompt() not implemented", thing=self.kind, command=command)

    def delete(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Delete the file library plugin.

        :param request: The HTTP request object.
        :type request: HttpRequest
        :param args: Additional positional arguments.
        :param kwargs: Additional keyword arguments.
        :return: JSON response indicating success or error.
        :rtype: SmarterJournaledJsonResponse

        :raises SAMPluginBrokerError:
            If the plugin or plugin metadata is not initialized.

        .. seealso::

            - `FileLibraryPlugin.delete`
            - `SmarterJournaledJsonResponse`
            - :meth:`SAMPluginBaseBroker.set_and_verify_name_param`
        """
        logger.debug("called for %s %s %s", self.kind, self.name, self.user_profile)
        command = SmarterJournalCliCommands(self.delete.__name__)
        self.set_and_verify_name_param(command=command)

        if not self.user:
            raise SAMBrokerError(
                message="User not authenticated. Cannot delete file library plugin.",
                thing=self.kind,
                command=SmarterJournalCliCommands.APPLY,
            )
        self.verify_ownership(self.plugin_meta, command)

        if not isinstance(self.plugin, FileLibraryPlugin):
            raise SAMPluginBrokerError(
                f"{self.formatted_class_name} {self.kind} plugin not initialized. Cannot delete",
                thing=self.kind,
                command=command,
            )
        if not isinstance(self.plugin_meta, PluginMeta):
            raise SAMPluginBrokerError(
                f"{self.formatted_class_name} {self.kind} plugin_meta not initialized. Cannot delete",
                thing=self.kind,
                command=command,
            )
        return self.delete_plugin(command)

    def deploy(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Deploy the file library plugin (not implemented).

        :raises SAMBrokerNotImplementedError:
            Always raised to indicate that this method is not implemented.

        :param request: The HTTP request object.
        :type request: HttpRequest
        :param args: Additional positional arguments.
        :param kwargs: Additional keyword arguments.
        :return: JSON response indicating error.
        :rtype: SmarterJournaledJsonResponse
        """
        logger.debug("called for %s %s %s", self.kind, self.name, self.user_profile)
        command = SmarterJournalCliCommands(self.deploy.__name__)
        raise SAMBrokerNotImplementedError("deploy() not implemented", thing=self.kind, command=command)

    def undeploy(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Undeploy the file library plugin (not implemented).

        :raises SAMBrokerNotImplementedError:
            Always raised to indicate that this method is not implemented.

        :param request: The HTTP request object.
        :type request: HttpRequest
        :param args: Additional positional arguments.
        :param kwargs: Additional keyword arguments.
        :return: JSON response indicating error.
        :rtype: SmarterJournaledJsonResponse
        """
        logger.debug(
            "called for %s %s %s",
            self.kind,
            self.name,
            self.user_profile,
        )
        command = SmarterJournalCliCommands(self.undeploy.__name__)
        raise SAMBrokerNotImplementedError("undeploy() not implemented", thing=self.kind, command=command)

    def logs(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Retrieve logs for the file library plugin (not implemented).

        :raises SAMBrokerNotImplementedError:
            Always raised to indicate that this method is not implemented.

        :param request: The HTTP request object.
        :type request: HttpRequest
        :param args: Additional positional arguments.
        :param kwargs: Additional keyword arguments.
        :return: JSON response indicating error.
        :rtype: SmarterJournaledJsonResponse
        """
        logger.debug("called for %s %s %s", self.kind, self.name, self.user_profile)
        command = SmarterJournalCliCommands(self.logs.__name__)
        raise SAMBrokerNotImplementedError("logs() not implemented", thing=self.kind, command=command)
