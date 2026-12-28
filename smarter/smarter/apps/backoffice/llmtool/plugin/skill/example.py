"""
A SkillPlugin's example manifest.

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
from smarter.apps.backoffice.llmtool.manifest.models.skill_plugin.const import (
    MANIFEST_KIND,
)
from smarter.apps.backoffice.llmtool.manifest.models.skill_plugin.model import (
    SAMSkillPlugin,
)
from smarter.apps.backoffice.llmtool.manifest.models.skill_plugin.spec import (
    SAMSkillPluginSpec,
    SkillData,
)
from smarter.common.api import SmarterApiVersions
from smarter.common.conf import smarter_settings
from smarter.lib import json
from smarter.lib.typing import SmarterDictType

from .records import SkillPluginRecords

EXAMPLE_SKILL = """---
name: meeting-notes
description: Turns raw meeting transcripts or rough notes into structured meeting notes with a summary, decisions, action items and open questions. Use when the user shares a meeting transcript or rough notes and asks for notes, minutes, a recap or action items.
---

# Meeting notes

## Instructions

1. Read the entire transcript before writing anything.
2. Fill in [the notes template](assets/template.md), section by section.
3. Every action item must have an owner. Never invent an owner. Use "Unassigned" instead.
4. Quote decisions as closely to the attendees' own words as possible.
"""
"""The SKILL.md of the example manifest."""


EXAMPLE_TEMPLATE = """# {Meeting title}

## Summary
## Decisions
## Action items
## Open questions
"""
"""The file that the example skill bundles."""


class SkillPluginExample(SkillPluginRecords):
    """
    The part of a SkillPlugin that has its example manifest.

    It has a complete example skill, with a bundled template.
    """

    @classmethod
    def example_manifest(cls, kwargs: Optional[SmarterDictType] = None) -> SmarterDictType:
        """
        Return an example manifest of a SkillPlugin, as JSON-compatible data.

        More examples are in ``smarter/plugins/skill/`` of https://github.com/smarter-sh/example-manifests.

        :param kwargs: Unused.
        :returns: The manifest.
        """
        metadata = SAMPluginCommonMetadata(
            name="meeting_notes",
            description="Turns raw meeting transcripts into structured notes with decisions and action items.",
            version="0.1.0",
            tags=["productivity", "meetings"],
            annotations={
                "smarter.sh/created_by": "smarter_skill_plugin_broker",
                "smarter.sh/plugin": "meeting_notes",
            },
            pluginClass=SAMPluginClasses.SKILL.value,
        )
        selector = SAMPluginCommonSpecSelector(
            directive=SAMPluginCommonSpecSelectorKeyDirectiveValues.SEARCHTERMS.value,
            searchTerms=["meeting notes", "meeting transcript", "action items", "minutes"],
        )
        prompt = SAMPluginCommonSpecPrompt(
            provider=smarter_settings.llm_default_provider,
            systemRole="You are a helpful assistant that produces clear, accurate meeting notes.",
            model=smarter_settings.llm_default_model,
            temperature=smarter_settings.llm_default_temperature,
            maxTokens=smarter_settings.llm_default_max_tokens,
        )
        spec = SAMSkillPluginSpec(
            selector=selector,
            prompt=prompt,
            skillData=SkillData(skill=EXAMPLE_SKILL, resources={"assets/template.md": EXAMPLE_TEMPLATE}),
        )
        status = SAMPluginCommonStatus(
            accountNumber="1234567890",
            username="example_user",
            recordLocator="abc123def456",
            created=datetime(2024, 1, 1, 0, 0, 0),
            modified=datetime(2024, 1, 1, 0, 0, 0),
        )
        sam_skill_plugin = SAMSkillPlugin(
            apiVersion=SmarterApiVersions.V1,
            kind=MANIFEST_KIND,
            metadata=metadata,
            spec=spec,
            status=status,
        )
        return json.loads(sam_skill_plugin.model_dump_json())
