"""A plugin as a manifest, in JSON and YAML."""

import datetime
from typing import Optional

import yaml

from smarter.apps.backoffice.llmtool.manifest.enum import SAMPluginSpecKeys
from smarter.apps.backoffice.llmtool.plugin.base.common import SmarterPluginError
from smarter.apps.backoffice.llmtool.plugin.base.readiness import PluginReadiness
from smarter.apps.core.account.models import UserProfile
from smarter.common.exceptions import SmarterConfigurationError
from smarter.lib import json
from smarter.lib.manifest.enum import SAMKeys
from smarter.lib.typing import SmarterDictType


class PluginSerialization(PluginReadiness):
    """Renders a plugin as its manifest, and reads YAML."""

    @classmethod
    def example_manifest(cls, kwargs: Optional[SmarterDictType] = None) -> SmarterDictType:
        """
        Return an example manifest for the plugin.

        Must be implemented by subclasses.

        :param kwargs: Optional keyword arguments to customize the example manifest.
        :type kwargs: Optional[SmarterDictType]
        :return: NotImplementedError
        :rtype: NotImplementedError
        """
        raise NotImplementedError()

    def to_json(self, version: str = "v1") -> Optional[SmarterDictType]:
        """
        Serialize the plugin as a JSON-compatible dictionary suitable for Pydantic import.

        This method generates a manifest representation of the plugin, combining Django ORM model
        data and serializer output into a structured dictionary that matches the Smarter API schema.
        It is primarily used to render plugin manifests for API responses and for interoperability
        with Pydantic models.

        The returned dictionary includes the following top-level keys:

            - ``apiVersion``: The manifest API version.
            - ``kind``: The manifest kind (plugin type).
            - ``metadata``: Plugin metadata, serialized from the Django ORM.
            - ``spec``: Specification section containing selector, prompt, and data.
            - ``status``: Status information including IDs, account number, username, and timestamps.

        The ``spec`` section is composed of:

            - ``selector``: Serialized plugin selector.
            - ``prompt``: Serialized plugin prompt.
            - ``data``: Serialized plugin data.

        The ``status`` section includes:

            - ``id``: PluginMeta primary key.
            - ``accountNumber``: Associated account number.
            - ``username``: Username of the plugin owner.
            - ``created``: ISO-formatted creation timestamp.
            - ``updated``: ISO-formatted update timestamp.

        :param version: The manifest version to serialize. Only ``"v1"`` is supported.
        :type version: str
        :return: A dictionary representing the plugin manifest, or None if not ready.
        :rtype: Optional[SmarterDictType]

        :raises SmarterConfigurationError: If serialization fails or the output is not a dictionary.
        :raises SmarterPluginError: If an unsupported version is requested.

        .. note::

            This method requires the plugin to be fully initialized and ready. All serializer
            properties must return valid data. If the plugin is not ready, None is returned.
        """

        # note: doing this to ensure that we can actually serialize the plugin data
        # pylint: disable=W0104
        {**self.plugin_data_serializer.data, "id": self.plugin_data.id if self.plugin_data else None}  # type: ignore[reportOptionalMemberAccess]

        if version == "v1":
            retval = {
                SAMKeys.APIVERSION.value: self.api_version,
                SAMKeys.KIND.value: self.kind,
                SAMKeys.METADATA.value: self.plugin_meta_serializer.data if self.plugin_meta_serializer else None,
                SAMKeys.SPEC.value: {
                    SAMPluginSpecKeys.SELECTOR.value: (
                        self.plugin_selector_serializer.data if self.plugin_selector_serializer else None
                    ),
                    SAMPluginSpecKeys.PROMPT.value: (
                        self.plugin_prompt_serializer.data if self.plugin_prompt_serializer else None
                    ),
                    SAMPluginSpecKeys.DATA.value: self.plugin_data_serializer.data,
                },
                SAMKeys.STATUS.value: {
                    "id": self.plugin_meta.id if self.plugin_meta else None,  # type: ignore[reportOptionalMemberAccess]
                    "accountNumber": (
                        self.user_profile.account.account_number if isinstance(self.user_profile, UserProfile) else None
                    ),
                    "username": (
                        self.user_profile.user.get_username() if isinstance(self.user_profile, UserProfile) else None
                    ),
                    "created": (
                        self.plugin_meta.created_at.isoformat()
                        if self.plugin_meta
                        and self.plugin_meta.created_at
                        and isinstance(self.plugin_meta.created_at, datetime.datetime)
                        else None
                    ),
                    "updated": (
                        self.plugin_meta.updated_at.isoformat()
                        if self.plugin_meta
                        and self.plugin_meta.updated_at
                        and isinstance(self.plugin_meta.updated_at, datetime.datetime)
                        else None
                    ),
                    # required by SAMPluginCommonStatus
                    "recordLocator": self.plugin_meta.record_locator if self.plugin_meta else None,
                    "modified": (
                        self.plugin_meta.updated_at.isoformat()
                        if self.plugin_meta
                        and self.plugin_meta.updated_at
                        and isinstance(self.plugin_meta.updated_at, datetime.datetime)
                        else None
                    ),
                },
            }
            if not isinstance(retval, dict):
                raise SmarterConfigurationError(f"{self.formatted_pluginbase_class_name}.to_json() error: {self.name}.")
            if not isinstance(self.plugin_data_serializer.data, dict):
                raise SmarterConfigurationError(
                    f"{self.formatted_pluginbase_class_name}.to_json() error: {self.name} plugin_data_serializer.data is not a dict."
                )
            return json.loads(json.dumps(retval))
        raise SmarterPluginError(f"Invalid version: {version}")

    @property
    def data(self) -> Optional[SmarterDictType]:
        """
        Return the plugin as a dictionary.

        :return: The plugin as a dictionary if ready, None otherwise.
        :rtype: Optional[dict]
        """
        if self.ready:
            return self.to_json()
        return None

    @property
    def yaml(self) -> str:
        """
        Return the plugin as a yaml string.

        :return: The plugin as a yaml string.
        :rtype: str

        :raises SmarterPluginError: If the plugin is not ready.
        """
        if not self.ready:
            raise SmarterPluginError("Plugin is not ready.")
        return yaml.dump(self.to_json())

    def yaml_to_json(self, yaml_string: str) -> SmarterDictType:
        """
        Convert a yaml string to a dictionary.

        :param yaml_string: The yaml string to convert.
        :type yaml_string: str
        :return: The converted dictionary.
        :rtype: dict
        :raises SmarterPluginError: If the yaml string is not valid.
        """

        if self.is_valid_yaml(yaml_string):
            return yaml.safe_load(yaml_string)
        raise SmarterPluginError("Invalid data: must be a dictionary or valid YAML.")

    def is_valid_yaml(self, data):
        """
        Validate a yaml string.

        :param data: The yaml string to validate.
        :type data: str
        :return: True if the yaml string is valid, False otherwise.
        :rtype: bool
        """
        try:
            yaml.safe_load(data)
            return True
        except yaml.YAMLError:
            return False
