"""
Provides the Pydantic models of the ``spec`` section of a StaticPlugin manifest.

It has the plugin's selector and prompt settings, and the data that the tool returns.
"""

import os
from typing import ClassVar

from pydantic import Field

from smarter.apps.backoffice.llmtool.manifest.enum import (
    SAMPluginSpecKeys,
)
from smarter.apps.backoffice.llmtool.manifest.models.common.plugin.spec import (
    SAMPluginCommonSpec,
)
from smarter.apps.core.manifest.models import SmarterBasePydanticModel

from .const import (
    MANIFEST_KIND,
)

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"
"""The name of this part of the manifest in the messages of validation errors, e.g. ``StaticPlugin.spec``."""


class SAMPluginStaticSpecData(SmarterBasePydanticModel):
    """The facts that a StaticPlugin returns to the LLM."""

    class_identifier: ClassVar[str] = f"{MODULE_IDENTIFIER}.{SAMPluginSpecKeys.DATA.value}"

    staticData: dict = Field(
        ...,
        description=(
            "The facts that the tool returns to the LLM, as a JSON object. Specific, well-named keys help the LLM"
            " to find the right one."
        ),
    )


class SAMPluginStaticSpec(SAMPluginCommonSpec):
    """The ``spec`` of a StaticPlugin manifest: the plugin fields, and the data that the tool returns."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    data: SAMPluginStaticSpecData = Field(
        ...,
        description="The data that the tool returns to the LLM.",
    )
