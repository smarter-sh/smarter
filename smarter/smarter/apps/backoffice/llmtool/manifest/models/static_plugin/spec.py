"""Smarter API Manifest - Plugin.spec."""

import os
from typing import ClassVar

from pydantic import Field
from smarter_types import SAMPluginClasses

from smarter.apps.backoffice.llmtool.manifest.enum import (
    SAMPluginSpecKeys,
)
from smarter.apps.backoffice.llmtool.manifest.models.common.plugin.spec import (
    SAMPluginCommonSpec,
)
from smarter.apps.backoffice.llmtool.manifest.models.static_plugin.const import (
    MANIFEST_KIND,
)
from smarter.lib.manifest.models import SmarterBasePydanticModel

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"


class SAMPluginStaticSpecData(SmarterBasePydanticModel):
    """Smarter API Plugin Manifest Plugin.spec.data."""

    class_identifier: ClassVar[str] = f"{MODULE_IDENTIFIER}.{SAMPluginSpecKeys.DATA.value}"

    staticData: dict = Field(
        ...,
        description=(
            f"{class_identifier}.staticData[obj]: Required. The static data returned by the {MANIFEST_KIND} when the "
            f"class is '{SAMPluginClasses.STATIC.value}'. LLM's are adept at understanding the context of "
            "json data structures. Try to provide granular and specific data elements."
        ),
    )


class SAMPluginStaticSpec(SAMPluginCommonSpec):
    """Smarter API Plugin Manifest Plugin.spec."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    data: SAMPluginStaticSpecData = Field(
        ...,
        description=(
            f"{class_identifier}.data[obj]: the json data returned by the {MANIFEST_KIND}. "
            f"This should be one of the following kinds: {SAMPluginClasses.all()}"
        ),
    )
