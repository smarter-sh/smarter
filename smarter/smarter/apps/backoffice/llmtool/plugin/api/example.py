"""
An ApiPlugin's example manifest.

``smarter manifest`` prints it, and the api contract publishes it.
"""

from datetime import datetime
from typing import Optional

from smarter_types import SAMPluginClasses

from smarter.apps.backoffice.llmtool.manifest.enum import (
    SAMPluginCommonSpecSelectorKeyDirectiveValues,
)
from smarter.apps.backoffice.llmtool.manifest.models.api_plugin.const import (
    MANIFEST_KIND,
)
from smarter.apps.backoffice.llmtool.manifest.models.api_plugin.model import (
    SAMApiPlugin,
)
from smarter.apps.backoffice.llmtool.manifest.models.api_plugin.spec import (
    ApiData,
    SAMApiPluginSpec,
)
from smarter.apps.backoffice.llmtool.manifest.models.common import (
    Parameter,
    ParameterType,
    RequestHeader,
    TestValue,
    UrlParam,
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
from smarter.common.api import SmarterApiVersions
from smarter.common.conf import smarter_settings
from smarter.lib import json
from smarter.lib.typing import SmarterDictType

from .records import ApiPluginRecords


class ApiPluginExample(ApiPluginRecords):
    """
    The part of an ApiPlugin that has its example manifest.

    It is built from the manifest's Pydantic models, so it is always valid.
    """

    @classmethod
    def example_manifest(cls, kwargs: Optional[SmarterDictType] = None) -> SmarterDictType:
        """
        Return an example manifest of an ApiPlugin, as JSON-compatible data.

        :param kwargs: Unused.
        :returns: The manifest.
        """
        # build out the sub-models first
        metadata = SAMPluginCommonMetadata(
            name="api_example",
            pluginClass=SAMPluginClasses.API.value,
            description="Get additional information about courses available at Stackademy.",
            version="0.1.0",
            tags=["api", "rest"],
            annotations={
                "smarter.sh/created_by": "smarter_api_plugin_broker",
                "smarter.sh/plugin": "api_example",
            },
        )
        selector = SAMPluginCommonSpecSelector(
            directive=SAMPluginCommonSpecSelectorKeyDirectiveValues.SEARCHTERMS.value,
            searchTerms=[
                "smarter",
                "users",
                smarter_settings.platform_admin_username,
            ],
        )
        prompt = SAMPluginCommonSpecPrompt(
            provider=smarter_settings.llm_default_provider,
            systemRole="You are a helpful sales agent for Stackademy. You can provide information about courses available at Stackademy.\n",
            model=smarter_settings.llm_default_model,
            temperature=smarter_settings.llm_default_temperature,
            maxTokens=smarter_settings.llm_default_max_tokens,
        )
        connection = "example_connection"
        api_data = ApiData(
            endpoint="/stackademy/course-catalogue/",
            method="GET",
            urlParams=[
                UrlParam(
                    key="max_cost",
                    value="500.00",
                ),
                UrlParam(
                    key="description",
                    value="Python",
                ),
            ],
            headers=[
                RequestHeader(name="X-Debug-Request", value="true"),
                RequestHeader(name="X-API-Key", value="your_api_key_here"),
                RequestHeader(name="Content-Type", value="application/json"),
                RequestHeader(name="Accept", value="application/json"),
                RequestHeader(name="X-Request-ID", value="12345"),
            ],
            body={},
            parameters=[
                Parameter(
                    name="max_cost",
                    type=ParameterType.STRING,
                    description="A ceiling on the maximum cost of the course.",
                    required=False,
                    default="500.00",
                ),
                Parameter(
                    name="description",
                    type=ParameterType.STRING,
                    description="A keyword to search for in the course description.",
                    required=False,
                    default="Python",
                ),
            ],
            testValues=[
                TestValue(
                    name="max_cost",
                    value="500.00",
                ),
                TestValue(
                    name="description",
                    value="Python",
                ),
            ],
            limit=100,
        )

        spec = SAMApiPluginSpec(
            selector=selector,
            prompt=prompt,
            connection=connection,
            apiData=api_data,
        )
        status = SAMPluginCommonStatus(
            accountNumber="0123456789",
            username=smarter_settings.platform_admin_username,
            recordLocator="abc123def456",
            created=datetime(2024, 1, 1, 0, 0, 0),
            modified=datetime(2024, 1, 1, 0, 0, 0),
        )

        # build the full Pydantic model from the sub-models
        sam_api_plugin = SAMApiPlugin(
            apiVersion=SmarterApiVersions.V1,
            kind=MANIFEST_KIND,
            metadata=metadata,
            spec=spec,
            status=status,
        )

        return json.loads(sam_api_plugin.model_dump_json())
