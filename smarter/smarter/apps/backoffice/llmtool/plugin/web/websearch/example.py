"""
A WebsearchPlugin's example manifest.

``smarter manifest`` prints it, and the api contract publishes it.
"""

from datetime import datetime
from typing import Optional

from smarter_types import SAMPluginClasses

from smarter.apps.backoffice.llmtool.manifest.enum import (
    SAMPluginCommonSpecSelectorKeyDirectiveValues,
)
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
from smarter.apps.backoffice.llmtool.manifest.models.websearch_plugin.const import (
    MANIFEST_KIND,
)
from smarter.apps.backoffice.llmtool.manifest.models.websearch_plugin.model import (
    SAMWebsearchPlugin,
)
from smarter.apps.backoffice.llmtool.manifest.models.websearch_plugin.spec import (
    SAMWebsearchPluginSpec,
    WebsearchData,
    WebsearchFetch,
    WebsearchSearch,
)
from smarter.common.api import SmarterApiVersions
from smarter.common.conf import smarter_settings
from smarter.lib import json
from smarter.lib.typing import SmarterDictType

from .records import WebsearchPluginRecords


class WebsearchPluginExample(WebsearchPluginRecords):
    """
    The part of a WebsearchPlugin that has its example manifest.

    It is built from the manifest's Pydantic models, so it is always valid.
    """

    @classmethod
    def example_manifest(cls, kwargs: Optional[SmarterDictType] = None) -> SmarterDictType:
        """
        Return an example manifest of a WebsearchPlugin, as JSON-compatible data.

        More examples are in ``smarter/plugins/websearch/`` of https://github.com/smarter-sh/example-manifests.

        :param kwargs: Unused.
        :returns: The manifest.
        """
        metadata = SAMPluginCommonMetadata(
            name="research_assistant",
            description="Researches any topic on the open web, and cites its sources.",
            version="0.1.0",
            tags=["websearch", "research"],
            annotations={
                "smarter.sh/created_by": "smarter_websearch_plugin_broker",
                "smarter.sh/plugin": "research_assistant",
            },
            pluginClass=SAMPluginClasses.WEBSEARCH.value,
        )
        selector = SAMPluginCommonSpecSelector(
            directive=SAMPluginCommonSpecSelectorKeyDirectiveValues.SEARCHTERMS.value,
            searchTerms=["search the web", "look up", "latest", "news", "research"],
        )
        prompt = SAMPluginCommonSpecPrompt(
            provider=smarter_settings.llm_default_provider,
            systemRole="You are a careful research assistant. Search the web, read the most relevant pages, and cite your sources.",
            model=smarter_settings.llm_default_model,
            temperature=smarter_settings.llm_default_temperature,
            maxTokens=smarter_settings.llm_default_max_tokens,
        )
        spec = SAMWebsearchPluginSpec(
            selector=selector,
            prompt=prompt,
            websearchData=WebsearchData(
                search=WebsearchSearch(provider="brave", apiKey="brave_search_api_key", maxResults=5),
                fetch=WebsearchFetch(maxCharacters=20_000),
                blockedDomains=["pinterest.com"],
            ),
        )
        status = SAMPluginCommonStatus(
            accountNumber="1234567890",
            username="example_user",
            recordLocator="abc123def456",
            created=datetime(2024, 1, 1, 0, 0, 0),
            modified=datetime(2024, 1, 1, 0, 0, 0),
        )
        sam_websearch_plugin = SAMWebsearchPlugin(
            apiVersion=SmarterApiVersions.V1,
            kind=MANIFEST_KIND,
            metadata=metadata,
            spec=spec,
            status=status,
        )
        return json.loads(sam_websearch_plugin.model_dump_json())
