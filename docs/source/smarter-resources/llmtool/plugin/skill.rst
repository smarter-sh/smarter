Skill LLMTool Plugin
====================

A SkillPlugin teaches an LLMClient how to do a task: how your company writes meeting notes, what a code review must check,
which words your brand never uses. The instructions are an Agent Skill, the
`open format <https://agentskills.io/specification>`__ that Anthropic introduced, so a skill that already works in Claude
works in Smarter with any LLM that can call tools.

Good instructions are long, and most conversations need few of them. A system prompt that held them all would be read,
and paid for, with every message. A skill is read in stages instead, each only when the one before it calls for it.

How It Works
------------

1. The LLM is offered a tool, whose description is the skill's own ``description``. That sentence or two is all that it reads
   at first.
2. If the task matches, the LLM calls the tool, and receives the skill's instructions, with the paths of the files that are
   bundled with it.
3. If the instructions refer to one of those files, such as a template, the LLM calls the tool again with its path, and
   receives that file.

The LLM works from what it reads. It can read a script that a skill bundles, as a reference, but the plugin doesn't run
it. Skills that depend on running their scripts, such as some that produce files, are therefore of limited use here.

The Manifest
------------

A skill is a ``SKILL.md`` file: a few lines of YAML, with at least a ``name`` and a ``description``, then instructions in
Markdown. ``spec.skillData`` holds it in one of two ways.

**Write it in the manifest**, in ``skill``. The ``|`` keeps the Markdown exactly as you wrote it. Files that it refers to go in
``resources``, by their paths:

.. literalinclude:: /_example-manifests/smarter/plugins/skill/skill-meeting-notes.yaml
   :language: yaml
   :caption: skill-meeting-notes.yaml

From `plugins/skill/skill-meeting-notes.yaml <https://github.com/smarter-sh/example-manifests/blob/main/smarter/plugins/skill/skill-meeting-notes.yaml>`__ in the :doc:`example manifests repository </smarter-framework/smarter-manifests/example-manifests>`.

**Or refer to it by its url**, in ``source``:

.. literalinclude:: /_example-manifests/smarter/plugins/skill/skill-anthropic-pdf.yaml
   :language: yaml
   :caption: skill-anthropic-pdf.yaml

From `plugins/skill/skill-anthropic-pdf.yaml <https://github.com/smarter-sh/example-manifests/blob/main/smarter/plugins/skill/skill-anthropic-pdf.yaml>`__ in the :doc:`example manifests repository </smarter-framework/smarter-manifests/example-manifests>`.

The url is a skill's folder in a public GitHub repository, or the https address of any ``SKILL.md`` file. Smarter retrieves the
skill, with the files that go with it, when you apply the manifest, and keeps that copy. Apply the manifest again for a newer version. Read
somebody else's skill before you use it, since your LLM will follow it. A url with a commit's SHA, in place of
``main``, always retrieves the version that you read.

A manifest has either ``skill`` or ``source``, and ``resources`` goes only with ``skill``. A skill may have up to 200,000 characters
and 100 bundled files. ``spec.selector`` and ``spec.prompt`` are the same for every kind of plugin: see
:ref:`llmtool-plugin-selector`.

Writing a Skill That Gets Used
------------------------------

Two descriptions look alike, and only one reaches the LLM. The ``description`` inside ``SKILL.md`` becomes the tool's
description. The manifest's ``metadata.description`` is for people. So the skill's own has to say both what the skill does and
when to use it, in the words that a person would: "Use when the user shares a meeting transcript and asks for notes, minutes
or a recap."

Keep the instructions to the steps and rules that the LLM wouldn't follow by itself, and move long reference material into
bundled files. An example of the input and the output that you want often does more than another paragraph of rules.

Choosing Another Kind
---------------------

A skill says how to do something. For facts to look up, use a :doc:`static Plugin <static>`, or a
:doc:`Vectorsearch <../../smarter-vectorsearch>` for long documents. A rule that must hold however the LLM behaves belongs in a
:doc:`Guardrail <../../smarter-guardrail>`, which Smarter enforces outside the model. The two halves of a job often go together: a
SkillPlugin with the procedure, and a :doc:`SqlPlugin <sql>` or an :doc:`ApiPlugin <api>` with the data.

Technical References
--------------------

- Class Reference: :py:class:`smarter.apps.backoffice.llmtool.plugin.skill.SkillPlugin`
- Django ORM Model: :py:class:`smarter.apps.backoffice.llmtool.models.PluginDataSkill`
- Remote skill retrieval: :py:mod:`smarter.apps.backoffice.llmtool.plugin.skill.sources`
- Agent Skills specification: https://agentskills.io/specification
- :doc:`SAM Broker <../sam/brokers/skill-plugin>`
- :doc:`SAM Pydantic Class Reference <../sam/models/skill-plugin>`

.. automodule:: smarter.apps.backoffice.llmtool.plugin.skill
    :members:
    :undoc-members:
    :inherited-members:
    :show-inheritance:

.. automodule:: smarter.apps.backoffice.llmtool.plugin.skill.sources.retrieval
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.backoffice.llmtool.plugin.skill.sources.github
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.backoffice.llmtool.plugin.skill.sources.http
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.backoffice.llmtool.plugin.skill.sources.const
    :members:
    :undoc-members:
    :show-inheritance:
