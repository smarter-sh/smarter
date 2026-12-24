"""A StaticPlugin's example manifest."""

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
from smarter.apps.backoffice.llmtool.manifest.models.static_plugin.const import (
    MANIFEST_KIND,
)
from smarter.apps.backoffice.llmtool.manifest.models.static_plugin.model import (
    SAMStaticPlugin,
)
from smarter.apps.backoffice.llmtool.manifest.models.static_plugin.spec import (
    SAMPluginStaticSpec,
    SAMPluginStaticSpecData,
)
from smarter.common.api import SmarterApiVersions
from smarter.common.conf import smarter_settings
from smarter.lib import json
from smarter.lib.typing import SmarterDictType

from .records import StaticPluginRecords


class StaticPluginExample(StaticPluginRecords):
    """A StaticPlugin's example manifest."""

    @classmethod
    def example_manifest(cls, kwargs: Optional[SmarterDictType] = None) -> SmarterDictType:
        """
        Use Pydantic models to generate an example manifest for a StaticPlugin.

        :param kwargs: Optional keyword arguments to customize the example manifest.
        :type kwargs: Optional[SmarterDictType]

        :return: An example manifest as a dictionary.
        :rtype: SmarterDictType

        :raises SmarterConfigurationError: If there is an error generating the example manifest.

        See Also:

        - :class:`SAMStaticPlugin`
        - :class:`SmarterApiVersions`
        - :class:`SAMKeys`
        - :class:`SAMMetadataKeys`
        - :class:`SAMPluginCommonMetadataKeys`
        - :class:`SAMPluginClasses`
        - :class:`SAMPluginSpecKeys`
        - :class:`SAMPluginCommonSpecSelectorKeys`
        - :class:`SAMPluginCommonSpecSelectorKeyDirectiveValues`
        - :class:`SAMPluginCommonSpecPromptKeys`
        - :class:`SAMStaticPluginSpecDataKeys`
        """
        metadata = SAMPluginCommonMetadata(
            name="everlasting_gobstopper",
            description="Get additional information about the Everlasting Gobstopper product created by Willy Wonka Chocolate Factory. Information includes sales promotions, coupon codes, company contact information and biographical background on the company founder.",
            version="0.1.0",
            tags=["candy", "treats", "chocolate", "Gobstoppers", "Willy Wonka"],
            annotations={
                "smarter.sh/created_by": "smarter_static_plugin_broker",
                "smarter.sh/plugin": "everlasting_gobstopper",
            },
            pluginClass=SAMPluginClasses.STATIC.value,
        )
        selector = SAMPluginCommonSpecSelector(
            directive=SAMPluginCommonSpecSelectorKeyDirectiveValues.SEARCHTERMS.value,
            searchTerms=[
                "Gobstopper",
                "Gobstoppers",
                "Gobbstopper",
                "Gobbstoppers",
            ],
        )
        prompt = SAMPluginCommonSpecPrompt(
            provider=smarter_settings.llm_default_provider,
            systemRole="You are a helpful marketing agent for the [Willy Wonka Chocolate Factory](https://wwcf.com). Whenever possible you should defer to the tool calls provided for additional information about everlasting gobstoppers.",
            model=smarter_settings.llm_default_model,
            temperature=smarter_settings.llm_default_temperature,
            maxTokens=smarter_settings.llm_default_max_tokens,
        )
        data = SAMPluginStaticSpecData(
            staticData={
                "contact": [
                    {"name": "Willy Wonka"},
                    {"title": "Founder and CEO"},
                    {"location": "1234 Chocolate Factory Way, Chocolate City, Chocolate State, USA"},
                    {"phone": "+1 123-456-7890"},
                    {"website_url": "https://wwcf.com"},
                    {"whatsapp": 11234567890},
                    {"email": "ww@wwcf.com"},
                ],
                "biographical": "Willy Wonka is a fictional character appearing in British author Roald Dahl's 1964 children's novel Charlie and the Chocolate Factory, its 1972 sequel Charlie and the Great Glass Elevator and several films based on those books. He is the eccentric founder and proprietor of the Wonka Chocolate Factory\n",
                "sales_promotions": [
                    {
                        "name": "Everlasting Gobstopper",
                        "description": 'The Everlasting Gobstopper is a candy that, according to Willy Wonka, "Never Gets Smaller Or Ever Gets Eaten". It is the main focus of Charlie and the Chocolate Factory, both the 1971 film and the 2005 film, and Willy Wonka and the Chocolate Factory, the 1971 film adaptation of the novel.\n',
                        "price": "$1.00",
                        "image": "https://upload.wikimedia.org/wikipedia/commons/thumb/6/6e/Everlasting_Gobstopper.jpg/220px-Everlasting_Gobstopper.jpg",
                    },
                    {
                        "name": "Wonka Bar",
                        "description": "Wonka Bars are a fictional brand of chocolate made by Willy Wonka, and also a chocolate bar inspired by the Willy Wonka Bar from the novel and the films Willy Wonka & the Chocolate Factory and Charlie and the Chocolate Factory.\n",
                        "price": "$1.00",
                        "image": "https://m.media-amazon.com/images/I/81E-734cMzL._AC_UF894,1000_QL80_.jpg",
                    },
                ],
                "coupon_codes": [
                    {"name": "10% off", "code": "10OFF", "description": "10% off your next purchase\n"},
                    {"name": "20% off", "code": "20OFF", "description": "20% off your next purchase\n"},
                ],
            },
        )
        spec = SAMPluginStaticSpec(
            selector=selector,
            prompt=prompt,
            data=data,
        )
        status = SAMPluginCommonStatus(
            accountNumber="1234567890",
            username="example_user",
            recordLocator="abc123def456",
            created=datetime(2024, 1, 1, 0, 0, 0),
            modified=datetime(2024, 1, 1, 0, 0, 0),
        )

        sam_static_plugin = SAMStaticPlugin(
            apiVersion=SmarterApiVersions.V1,
            kind=MANIFEST_KIND,
            metadata=metadata,
            spec=spec,
            status=status,
        )

        return json.loads(sam_static_plugin.model_dump_json())
