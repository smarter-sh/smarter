"""
A Plugin that provides an Agent Skill to the LLM, per the SKILL.md standard.

.. note::

    This is a complex AI resource that exists within the following class hierarchy

    1. Smarter Skill Plugin: The plugin that contains, or refers to, an Agent Skill: a SKILL.md document plus any bundled files.
    2. Smarter LLMClient: The prompting resource (LLMClient, Agent, Workflow unit, etcetera) that includes the Skill Plugin.

.. note::

    An Agent Skill is a ``SKILL.md`` document -- YAML frontmatter containing at least ``name``
    and ``description``, followed by Markdown instructions -- plus any bundled files, such as
    ``scripts/``, ``references/`` and ``assets/``, that the instructions refer to by relative path.
    A SkillPlugin manifest either contains the SKILL.md verbatim, or refers to it by URL, such
    as a skill in Anthropic's https://github.com/anthropics/skills repository.

    The SkillPlugin implements the progressive disclosure of the Agent Skills specification:

    1. The skill's ``description`` is the description of the plugin's tool, which tells the
       LLM what the skill does and when to use it.
    2. When the LLM invokes the tool, it receives the skill's instructions and the paths of
       its bundled files.
    3. The LLM invokes the tool again, with a ``resource`` path, to read a bundled file only
       when the instructions call for it.

.. sphinx note: /_example-manifests/ is the clone of smarter-sh/example-manifests that docs/source/conf.py makes.

.. literalinclude:: /_example-manifests/smarter/plugins/skill/skill-code-review.yaml
    :language: yaml
    :caption: 1.) Example Skill Plugin Manifest, containing a SKILL.md verbatim

From `plugins/skill/skill-code-review.yaml
<https://github.com/smarter-sh/example-manifests/blob/main/smarter/plugins/skill/skill-code-review.yaml>`__ in the
:doc:`example manifests repository </smarter-framework/smarter-manifests/example-manifests>`.

.. literalinclude:: /_example-manifests/smarter/plugins/skill/skill-anthropic-pdf.yaml
    :language: yaml
    :caption: 2.) Example Skill Plugin Manifest, referring to a skill on GitHub

From `plugins/skill/skill-anthropic-pdf.yaml
<https://github.com/smarter-sh/example-manifests/blob/main/smarter/plugins/skill/skill-anthropic-pdf.yaml>`__ in the
:doc:`example manifests repository </smarter-framework/smarter-manifests/example-manifests>`.

.. literalinclude:: /_example-manifests/smarter/llm-clients/llmclient-example.yaml
    :language: yaml
    :caption: 3.) Example LLMClient Manifest

From `llm-clients/llmclient-example.yaml
<https://github.com/smarter-sh/example-manifests/blob/main/smarter/llm-clients/llmclient-example.yaml>`__ in the
:doc:`example manifests repository </smarter-framework/smarter-manifests/example-manifests>`.

.. seealso::

    - Agent Skills specification: https://agentskills.io/specification
    - Anthropic's skills repository: https://github.com/anthropics/skills

.. note::

    **Experimental.** The SkillPlugin was designed and coded by Claude Code (Anthropic's
    Claude Opus 5.5), with Lawrence McDaniel as co-author. It is experimental, and will
    be documented.

:class:`SkillPlugin` combines the classes of this package, each of which holds one part of the plugin:

    - ``records``: its manifest and database rows, and the skill retrieved from its source.
    - ``example``: its example manifest.
    - ``tool``: its tool definition.
    - ``tool_calls``: the skill's instructions, or one of its bundled files.
    - ``sources``: retrieving a skill from a url or a GitHub repository.
    - ``common``: the logging switch, tool parameter and error class that these modules share.
"""

from typing import Optional

from smarter.apps.backoffice.llmtool.manifest.models.common.plugin.model import (
    SAMPluginCommon,
)
from smarter.apps.backoffice.llmtool.manifest.models.skill_plugin.const import (
    MANIFEST_KIND,
)

from .example import SkillPluginExample
from .tool import SkillPluginTool
from .tool_calls import SkillPluginToolCalls


class SkillPlugin(SkillPluginToolCalls, SkillPluginTool, SkillPluginExample):
    """
    Implements a plugin that provides an Agent Skill to the LLM.

    A skill teaches the LLM a repeatable procedure, workflow or domain-specific technique,
    expressed as a ``SKILL.md`` document, rather than returning a data payload or executing
    a remote query. The skill is either contained verbatim in the plugin manifest, or
    retrieved from a remote source, such as a GitHub repository, when the manifest is applied.

    **Key Features:**

        - Accepts an unmodified SKILL.md document, validated against the Agent Skills specification.
        - Accepts a URL of a skill on GitHub, or of any SKILL.md file, in lieu of the document itself.
        - Stores the skill's bundled files, which the LLM can read on demand.
        - Provides a tool definition compatible with OpenAI function calling.
        - Emits signals when the plugin is called and when it responds.

    **Example Use Cases:**

        - Teaching an llmclient a company's code review standards, or brand voice.
        - Teaching an llmclient a database schema and the rules for querying it.
        - Reusing a published skill, such as Anthropic's pdf or mcp-builder skills.

    .. seealso::

        :class:`PluginBase`
        :class:`PluginDataSkill`
        :class:`PluginSkillSerializer`
        :py:mod:`smarter.apps.backoffice.llmtool.plugin.skill.sources`
        `OpenAI Function Calling Quickstart <https://platform.openai.com/docs/assistants/tools/function-calling/quickstart>`_
    """

    def __init__(
        self,
        *args,
        manifest: Optional[SAMPluginCommon] = None,
        **kwargs,
    ):
        self._retrieved_skill = None
        super().__init__(*args, manifest=manifest, **kwargs)

    @property
    def kind(self) -> str:
        """
        Returns the kind identifier for this plugin.

        :returns: The string identifier representing the plugin kind.
        :rtype: str

        :example:

            >>> SkillPlugin().kind
            'SkillPlugin'
        """
        return MANIFEST_KIND
