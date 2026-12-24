"""An ImageSearchPlugin's example manifest."""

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
from smarter.apps.backoffice.llmtool.manifest.models.image_search_plugin.const import (
    MANIFEST_KIND,
)
from smarter.apps.backoffice.llmtool.manifest.models.image_search_plugin.model import (
    SAMImageSearchPlugin,
)
from smarter.apps.backoffice.llmtool.manifest.models.image_search_plugin.spec import (
    ImageSearchData,
    ImageSearchFilters,
    ImageSearchParams,
    SAMImageSearchPluginSpec,
)
from smarter.common.api import SmarterApiVersions
from smarter.common.conf import smarter_settings
from smarter.lib import json
from smarter.lib.typing import SmarterDictType

from .records import ImageSearchPluginRecords


class ImageSearchPluginExample(ImageSearchPluginRecords):
    """An ImageSearchPlugin's example manifest."""

    @classmethod
    def example_manifest(cls, kwargs: Optional[SmarterDictType] = None) -> SmarterDictType:
        """
        Use Pydantic models to generate an example manifest for an ImageSearchPlugin.

        :param kwargs: Optional keyword arguments to customize the example manifest.
        :return: An example manifest as a dictionary.

        See Also:

        - :class:`SAMImageSearchPlugin`
        - ``smarter/plugins/image-search/`` in https://github.com/smarter-sh/example-manifests for more examples.
        """
        metadata = SAMPluginCommonMetadata(
            name="safe_image_search",
            description="Finds kid-friendly, freely licensed images from Wikimedia Commons.",
            version="0.1.0",
            tags=["imagesearch", "kid-friendly"],
            annotations={
                "smarter.sh/created_by": "smarter_image_search_plugin_broker",
                "smarter.sh/plugin": "safe_image_search",
            },
            pluginClass=SAMPluginClasses.IMAGE_SEARCH.value,
        )
        selector = SAMPluginCommonSpecSelector(
            directive=SAMPluginCommonSpecSelectorKeyDirectiveValues.SEARCHTERMS.value,
            searchTerms=["image", "picture", "photo", "show me"],
        )
        prompt = SAMPluginCommonSpecPrompt(
            provider=smarter_settings.llm_default_provider,
            systemRole="You are a friendly assistant for children. Show images that help to explain your answers.",
            model=smarter_settings.llm_default_model,
            temperature=smarter_settings.llm_default_temperature,
            maxTokens=smarter_settings.llm_default_max_tokens,
        )
        spec = SAMImageSearchPluginSpec(
            selector=selector,
            prompt=prompt,
            imageSearchData=ImageSearchData(
                searchParams=ImageSearchParams(count=5, safesearch="strict"),
                filters=ImageSearchFilters(minWidth=400, allowedDomains=["wikimedia.org"]),
            ),
        )
        status = SAMPluginCommonStatus(
            accountNumber="1234567890",
            username="example_user",
            recordLocator="abc123def456",
            created=datetime(2024, 1, 1, 0, 0, 0),
            modified=datetime(2024, 1, 1, 0, 0, 0),
        )
        sam_image_search_plugin = SAMImageSearchPlugin(
            apiVersion=SmarterApiVersions.V1,
            kind=MANIFEST_KIND,
            metadata=metadata,
            spec=spec,
            status=status,
        )
        return json.loads(sam_image_search_plugin.model_dump_json())
