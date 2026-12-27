"""
Renders a plugin as its manifest, in JSON and YAML.

``smarter get`` and ``smarter describe`` return the manifest, which can be edited and applied again.
"""

import datetime
from typing import Optional

import yaml

from smarter.apps.backoffice.llmtool.manifest.enum import SAMPluginSpecKeys
from smarter.apps.core.account.models import UserProfile
from smarter.common.exceptions import SmarterConfigurationError
from smarter.lib import json
from smarter.lib.manifest.enum import SAMKeys
from smarter.lib.typing import SmarterDictType

from .common import SmarterPluginError
from .readiness import PluginReadiness


class PluginSerialization(PluginReadiness):
    """
    The part of a plugin that renders its manifest, and that reads YAML.

    The manifest is built from the plugin's rows. Each kind of plugin renders its own data, and overrides
    :meth:`example_manifest`.
    """

    @classmethod
    def example_manifest(cls, kwargs: Optional[SmarterDictType] = None) -> SmarterDictType:
        """
        Return an example manifest of the kind of plugin.

        :param kwargs: Unused.
        :returns: The manifest, as JSON-compatible data.
        :raises NotImplementedError: If the subclass doesn't implement it.
        """
        raise NotImplementedError()

    def to_json(self, version: str = "v1") -> Optional[SmarterDictType]:
        """
        Return the plugin's manifest, as JSON-compatible data, built from its rows.

        It has every section of a manifest: ``apiVersion``, ``kind``, ``metadata``, ``spec`` (the selector, the prompt
        settings and the data), and the read-only ``status``: the plugin's id and record locator, its owner's account
        number and username, and when it was created and updated.

        The data is under ``data``. A kind of plugin whose manifest has another key for it, e.g. ``sqlData``, replaces
        it in its own ``to_json``.

        :param version: The manifest's api version. Only ``v1`` is supported.
        :returns: The manifest.
        :raises SmarterConfigurationError: If the plugin's data is not a dict.
        :raises SmarterPluginError: If the version is not supported.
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
        Return the plugin's manifest, as a dict.

        :returns: The manifest, or None if the plugin is not ready.
        """
        if self.ready:
            return self.to_json()
        return None

    @property
    def yaml(self) -> str:
        """
        Return the plugin's manifest, as YAML.

        :returns: The YAML text.
        :raises SmarterPluginError: If the plugin is not ready.
        """
        if not self.ready:
            raise SmarterPluginError("Plugin is not ready.")
        return yaml.dump(self.to_json())

    def yaml_to_json(self, yaml_string: str) -> SmarterDictType:
        """
        Convert a yaml string to a dictionary.

        :param yaml_string: The yaml string to convert.
        :returns: The converted dictionary.
        :raises SmarterPluginError: If the yaml string is not valid.
        """

        if self.is_valid_yaml(yaml_string):
            return yaml.safe_load(yaml_string)
        raise SmarterPluginError("Invalid data: must be a dictionary or valid YAML.")

    def is_valid_yaml(self, data):
        """
        Validate a yaml string.

        :param data: The yaml string to validate.
        :returns: True if the yaml string is valid, False otherwise.
        """
        try:
            yaml.safe_load(data)
            return True
        except yaml.YAMLError:
            return False
