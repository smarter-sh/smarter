"""
An ImageSearchPlugin's manifest and rows.

The manifest is a
:class:`~smarter.apps.backoffice.llmtool.manifest.models.image_search_plugin.model.SAMImageSearchPlugin`, and the
plugin's data a :class:`~smarter.apps.backoffice.llmtool.models.PluginDataImageSearch`.
"""

from typing import Optional, Type

from smarter_types import SAMPluginClasses

from smarter.apps.backoffice.llmtool.manifest.enum import SAMPluginSpecKeys
from smarter.apps.backoffice.llmtool.manifest.models.image_search_plugin.const import (
    CREDENTIALS_HELP,
)
from smarter.apps.backoffice.llmtool.manifest.models.image_search_plugin.model import (
    SAMImageSearchPlugin,
)
from smarter.apps.backoffice.llmtool.manifest.models.image_search_plugin.spec import (
    ImageSearchData,
    ImageSearchFilters,
    ImageSearchParams,
)
from smarter.apps.backoffice.llmtool.models import PluginDataImageSearch
from smarter.apps.backoffice.llmtool.plugin.base import PluginBase, SmarterPluginError
from smarter.apps.backoffice.llmtool.plugin.request import PluginRequest
from smarter.apps.backoffice.llmtool.serializers import PluginImageSearchSerializer
from smarter.apps.core.secret.utils import usable_secret_value
from smarter.lib import json, logging
from smarter.lib.manifest.enum import SAMKeys
from smarter.lib.typing import SmarterDictType

from .brave import BRAVE_PROVIDER
from .common import SmarterImageSearchRequestError, should_log

logger = logging.getSmarterLogger(__name__, condition_func=should_log)


class ImageSearchPluginRecords(PluginBase):
    """
    The part of an ImageSearchPlugin that reads its manifest, and reads and writes its rows.

    It also reads the Brave Search api key, from a Secret that the plugin's user may use.
    """

    SAMPluginType = SAMImageSearchPlugin
    _manifest: Optional[SAMImageSearchPlugin] = None
    _metadata_class: str = SAMPluginClasses.IMAGE_SEARCH.value
    _plugin_data: Optional[PluginDataImageSearch] = None
    _plugin_data_serializer: Optional[PluginImageSearchSerializer] = None

    @property
    def manifest(self) -> Optional[SAMImageSearchPlugin]:
        """
        Return the Pydantic model representation of the plugin manifest.

        If the manifest has not been set but the plugin is in a ready state, it is
        reconstructed from the Django ORM data, using :meth:`to_json`.

        :returns: The manifest, or ``None`` if unavailable.
        """
        if not self._manifest and self.ready:
            manifest_json = self.to_json()
            if manifest_json is not None:
                self._manifest = SAMImageSearchPlugin(**manifest_json)  # type: ignore[call-arg]
        return self._manifest

    @property
    def plugin_data(self) -> Optional[PluginDataImageSearch]:
        """
        Return the plugin data as a Django ORM instance.

        :returns: The image search configuration, or ``None`` if unavailable.
        """
        if self._plugin_data:
            return self._plugin_data
        if not self.plugin_meta:
            return None
        try:
            self._plugin_data = PluginDataImageSearch.get_cached_object(plugin=self.plugin_meta)  # type: ignore[assignment]
            return self._plugin_data
        except PluginDataImageSearch.DoesNotExist:
            logger.debug(
                "no existing PluginDataImageSearch found in database for plugin_meta: %s",
                self.plugin_meta,
            )
        if self._manifest:
            # the Plugin exists in the database, AND we've received manifest data from the cli.
            plugin_data_django_model = self.plugin_data_django_model
            if plugin_data_django_model is None:
                raise SmarterPluginError(f"{self.formatted_class_name}.plugin_data() the manifest has no plugin data.")
            self._plugin_data = PluginDataImageSearch(**plugin_data_django_model)
            self._plugin_data.save()
        return self._plugin_data

    @property
    def plugin_data_class(self) -> Type[PluginDataImageSearch]:
        """Return the Django ORM class used for image search plugin data."""
        return PluginDataImageSearch

    @property
    def plugin_data_serializer(self) -> PluginImageSearchSerializer:
        """Return the serializer instance for the plugin's image search data."""
        if not self._plugin_data_serializer:
            self._plugin_data_serializer = PluginImageSearchSerializer(self.plugin_data)
        return self._plugin_data_serializer

    @property
    def plugin_data_serializer_class(self) -> Type[PluginImageSearchSerializer]:
        """Return the plugin data serializer class."""
        return PluginImageSearchSerializer

    @property
    def plugin_data_django_model(self) -> Optional[SmarterDictType]:
        """
        Transform the Pydantic manifest into a Django ORM-compatible dictionary.

        :returns: A dictionary of :class:`PluginDataImageSearch` fields, or ``None`` if the manifest is not available.
        """
        if not self._manifest:
            return None
        data: ImageSearchData = self._manifest.spec.imageSearchData
        params: ImageSearchParams = data.searchParams
        filters: ImageSearchFilters = data.filters
        return {
            "plugin": self.plugin_meta,
            "description": self._manifest.metadata.description,
            "api_key_secret_name": data.apiKey,
            "query_terms": data.queryTerms,
            "llm_search_params": data.llmSearchParams,
            "count": params.count,
            "country": params.country,
            "search_lang": params.searchLang,
            "safesearch": params.safesearch,
            "spellcheck": params.spellcheck,
            "file_type": filters.fileType,
            "min_width": filters.minWidth,
            "min_height": filters.minHeight,
            "allowed_domains": list(filters.allowedDomains or []),
            "blocked_domains": list(filters.blockedDomains or []),
            "validate_urls": data.validateUrls,
            "timeout": data.timeout,
            "cache_ttl": data.cacheTtl,
        }

    # -------------------------------------------------------------------------
    # tool calls
    # -------------------------------------------------------------------------
    def api_key(self) -> Optional[str]:
        """
        Return the Brave Search API key, from a Secret that the plugin's user may use.

        The plugin's user may use a Secret of their account, or of the platform account, whose
        brave_search_api_key every account's copy of the example ImageSearchPlugins shares. See
        :meth:`smarter.apps.core.secret.models.SecretQuerySet.with_use_permission_for`. If it is
        unavailable, a warning explains how to create it.

        :returns: The api key, or None if there is no such Secret that the user may use.
        """
        plugin_data: PluginDataImageSearch = self.plugin_data  # type: ignore[assignment]
        name = plugin_data.api_key_secret_name
        user = self.user or (self.user_profile.user if self.user_profile else None)
        value = usable_secret_value(name, user)
        if not value:
            logger.warning(
                "plugin %s cannot search for images, and returns an empty list: the Brave Search API key Secret "
                "%s is missing or not readable. %s",
                self.name,
                name,
                CREDENTIALS_HELP,
            )
        return value

    def _required_api_key(self, plugin_request: Optional[PluginRequest]) -> str:
        """
        Return the plugin's Brave Search API key.

        :param plugin_request: The tool call's request lifecycle signals, if any, which send
            ``authentication_failed`` if there is no key.
        :returns: The api key.
        :raises SmarterImageSearchRequestError: If the plugin has no api key.
        """
        api_key = self.api_key()
        if not api_key:
            error = f"{self.name} has no Brave Search API key."
            if plugin_request:
                plugin_request.authentication_failed(provider=BRAVE_PROVIDER, error=error)
            raise SmarterImageSearchRequestError(error)
        return api_key

    def to_json(self, version: str = "v1") -> Optional[SmarterDictType]:
        """
        Serialize the ImageSearchPlugin to a JSON-compatible dictionary suitable for Pydantic import.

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
