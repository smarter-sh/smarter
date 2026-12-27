"""The manifest of a StaticPlugin."""

from typing import ClassVar

from pydantic import Field

from smarter.apps.backoffice.llmtool.manifest.models.common.plugin.model import (
    SAMPluginCommon,
)
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .const import MANIFEST_KIND
from .spec import SAMPluginStaticSpec

MODULE_IDENTIFIER = MANIFEST_KIND


logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PLUGIN_LOGGING])


class SAMStaticPlugin(SAMPluginCommon):
    """The manifest of a StaticPlugin: a tool that returns facts written in the manifest itself."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    spec: SAMPluginStaticSpec = Field(
        ...,
        description=f"The settings of the {MANIFEST_KIND}.",
    )
