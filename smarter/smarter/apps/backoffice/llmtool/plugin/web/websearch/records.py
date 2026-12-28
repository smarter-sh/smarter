"""
A WebsearchPlugin's manifest and rows.

The manifest is a :class:`~smarter.apps.backoffice.llmtool.manifest.models.websearch_plugin.model.SAMWebsearchPlugin`,
and the plugin's data a :class:`~smarter.apps.backoffice.llmtool.models.PluginDataWebsearch`.
"""

from typing import Optional, Type

from smarter_types import SAMPluginClasses

from smarter.apps.backoffice.llmtool.manifest.enum import SAMPluginSpecKeys
from smarter.apps.backoffice.llmtool.manifest.models.websearch_plugin.const import (
    DEFAULT_FETCH_CHARACTERS,
    DEFAULT_MAX_RESULTS,
)
from smarter.apps.backoffice.llmtool.manifest.models.websearch_plugin.enum import (
    WebsearchSafeSearch,
)
from smarter.apps.backoffice.llmtool.manifest.models.websearch_plugin.model import (
    SAMWebsearchPlugin,
)
from smarter.apps.backoffice.llmtool.manifest.models.websearch_plugin.spec import (
    WebsearchData,
)
from smarter.apps.backoffice.llmtool.models import PluginDataWebsearch
from smarter.apps.backoffice.llmtool.plugin.base import PluginBase, SmarterPluginError
from smarter.apps.backoffice.llmtool.serializers import PluginWebsearchSerializer
from smarter.apps.core.secret.models import Secret
from smarter.apps.core.secret.utils import usable_secret
from smarter.lib import json, logging
from smarter.lib.manifest.enum import SAMKeys
from smarter.lib.typing import SmarterDictType

from .common import SmarterWebsearchPluginError, should_log

logger = logging.getSmarterLogger(__name__, condition_func=should_log)


class WebsearchPluginRecords(PluginBase):
    """
    The part of a WebsearchPlugin that reads its manifest, and reads and writes its rows.

    It also finds the Secret of the search api's key, among those that the plugin's user may use.
    """

    SAMPluginType = SAMWebsearchPlugin
    _manifest: Optional[SAMWebsearchPlugin] = None
    _metadata_class: str = SAMPluginClasses.WEBSEARCH.value
    _plugin_data: Optional[PluginDataWebsearch] = None
    _plugin_data_serializer: Optional[PluginWebsearchSerializer] = None

    @property
    def manifest(self) -> Optional[SAMWebsearchPlugin]:
        """
        Return the Pydantic model representation of the plugin manifest.

        If the manifest has not been set but the plugin is in a ready state, it is
        reconstructed from the Django ORM data, using :meth:`to_json`.

        :returns: The manifest, or ``None`` if unavailable.
        """
        if not self._manifest and self.ready:
            manifest_json = self.to_json()
            if manifest_json is not None:
                self._manifest = SAMWebsearchPlugin(**manifest_json)  # type: ignore[call-arg]
        return self._manifest

    @property
    def plugin_data(self) -> Optional[PluginDataWebsearch]:
        """
        Return the plugin data as a Django ORM instance.

        :returns: The websearch configuration, or ``None`` if unavailable.
        """
        if self._plugin_data:
            return self._plugin_data
        if not self.plugin_meta:
            return None
        try:
            self._plugin_data = PluginDataWebsearch.get_cached_object(plugin=self.plugin_meta)  # type: ignore[assignment]
            return self._plugin_data
        except PluginDataWebsearch.DoesNotExist:
            logger.debug(
                "no existing PluginDataWebsearch found in database for plugin_meta: %s",
                self.plugin_meta,
            )
        if self._manifest:
            # the Plugin exists in the database, AND we've received manifest data from the cli.
            plugin_data_django_model = self.plugin_data_django_model
            if plugin_data_django_model is None:
                raise SmarterPluginError(f"{self.formatted_class_name}.plugin_data() the manifest has no plugin data.")
            self._plugin_data = PluginDataWebsearch(**plugin_data_django_model)
            self._plugin_data.save()
        return self._plugin_data

    @property
    def plugin_data_class(self) -> Type[PluginDataWebsearch]:
        """Return the Django ORM class used for websearch plugin data."""
        return PluginDataWebsearch

    @property
    def plugin_data_serializer(self) -> PluginWebsearchSerializer:
        """Return the serializer instance for the plugin's websearch data."""
        if not self._plugin_data_serializer:
            self._plugin_data_serializer = PluginWebsearchSerializer(self.plugin_data)
        return self._plugin_data_serializer

    @property
    def plugin_data_serializer_class(self) -> Type[PluginWebsearchSerializer]:
        """Return the plugin data serializer class."""
        return PluginWebsearchSerializer

    def resolve_api_key_secret(self, name: str) -> Secret:
        """
        Return the Secret, which the plugin's user may use, that contains the web search API key.

        The plugin's user may use a Secret of their account, or of the platform account, e.g. its
        tavily_api_key, which every account's copy of the example WebsearchPlugins shares. Smarter
        fixes the web search API that receives the key, and never returns its value to the user.
        See :meth:`smarter.apps.core.secret.models.SecretQuerySet.with_use_permission_for`.

        :param name: The name of the Secret.
        :returns: The Secret.
        :raises SmarterWebsearchPluginError: If there is no such Secret that the user may use.
        """
        user = self.user or (self.user_profile.user if self.user_profile else None)
        secret = usable_secret(name, user)
        if secret is None:
            raise SmarterWebsearchPluginError(
                f"{self.formatted_class_name}: the web search api key Secret {name} does not exist, or is not accessible."
            )
        return secret

    @property
    def plugin_data_django_model(self) -> Optional[SmarterDictType]:
        """
        Transform the Pydantic manifest into a Django ORM-compatible dictionary.

        The web search api key is resolved from the name of its Smarter Secret.

        :returns: A dictionary of :class:`PluginDataWebsearch` fields, or ``None`` if the manifest is not available.
        :raises SmarterWebsearchPluginError: If the api key Secret does not exist, or is not accessible.
        """
        if not self._manifest:
            return None
        data: WebsearchData = self._manifest.spec.websearchData
        search, fetch = data.search, data.fetch
        return {
            "plugin": self.plugin_meta,
            "description": self._manifest.metadata.description,
            "search_provider": search.provider if search else None,
            "search_api_key": self.resolve_api_key_secret(search.apiKey) if search else None,
            "search_max_results": search.maxResults if search else DEFAULT_MAX_RESULTS,
            "search_safe_search": search.safeSearch if search else WebsearchSafeSearch.MODERATE.value,
            "search_country": search.country if search else None,
            "search_language": search.language if search else None,
            "search_freshness": search.freshness if search else None,
            "fetch_enabled": bool(fetch),
            "fetch_max_characters": fetch.maxCharacters if fetch else DEFAULT_FETCH_CHARACTERS,
            "fetch_respect_robots_txt": fetch.respectRobotsTxt if fetch else True,
            "allowed_domains": list(data.allowedDomains or []),
            "blocked_domains": list(data.blockedDomains or []),
            "timeout": data.timeout,
            "cache_ttl": data.cacheTtl,
        }

    def to_json(self, version: str = "v1") -> Optional[SmarterDictType]:
        """
        Serialize the WebsearchPlugin to a JSON-compatible dictionary suitable for Pydantic import.

        The web search api key is rendered as the name of its Secret, never its value.

        :param version: The API version to use for serialization. Only "v1" is supported.
        :returns: A dictionary representing the plugin in JSON format, or ``None`` if the plugin is not ready.
        :raises SmarterPluginError: If an unsupported version is specified.
        """
        if not self.ready:
            return None
        if version != "v1":
            raise SmarterPluginError(f"Invalid version: {version}")
        retval = super().to_json(version=version)
        if not isinstance(retval, dict) or not self.plugin_data:
            raise SmarterPluginError(
                f"{self.formatted_class_name}.to_json() error: {self.name} plugin data is not a valid JSON object."
            )
        spec = retval[SAMKeys.SPEC.value]
        spec.pop(SAMPluginSpecKeys.DATA.value, None)
        spec[self.data_key] = self.plugin_data.manifest_data()
        return json.loads(json.dumps(retval))
