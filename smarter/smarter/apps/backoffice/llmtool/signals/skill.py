"""
The signals of SkillPlugin tool calls, and of the retrieval of remote skills.

One tool call sends ``started``, then ``responded`` or ``failed``, and always ``completed``. The retrieval of a remote
skill, which happens when the plugin's manifest is applied, has its own three signals.

The receivers in :mod:`smarter.apps.backoffice.llmtool.receivers.skill` log them.
"""

from django.dispatch import Signal

skill_plugin_request_started = Signal()
"""
Sent when a SkillPlugin tool call begins: a request for the skill's instructions, or one of its bundled files.

:param plugin: The SkillPlugin instance.
:param function_args: The tool call's arguments, as the LLM sent them.

.. code-block:: python

    skill_plugin_request_started.send(sender=self.__class__, plugin=self, function_args=function_args)
"""

skill_plugin_responded = Signal()
"""
Sent when a SkillPlugin tool call returns its response to the LLM.

:param plugin: The SkillPlugin instance.
:param response: The skill's instructions, or the bundled file.
:param cached: Always False. A SkillPlugin reads the skill that was stored when its manifest was applied.
:param resource: The bundled file that was requested, or None for the instructions.

.. code-block:: python

    skill_plugin_responded.send(sender=self.__class__, plugin=self, response={"instructions": "..."}, cached=False, resource="assets/template.md")
"""

skill_plugin_failed = Signal()
"""
Sent when a SkillPlugin tool call fails, whether it raises or returns an empty response to the LLM.

:param plugin: The SkillPlugin instance.
:param error: What went wrong. It never contains credentials.

.. code-block:: python

    skill_plugin_failed.send(sender=self.__class__, plugin=self, error="resource not found: assets/missing.md")
"""

skill_plugin_request_completed = Signal()
"""
Sent when a SkillPlugin tool call ends, successfully or not.

It is always the last signal of the call.

:param plugin: The SkillPlugin instance.
:param success: False if skill_plugin_failed was sent.
:param duration: The seconds that the tool call took.

.. code-block:: python

    skill_plugin_request_completed.send(sender=self.__class__, plugin=self, success=True, duration=0.42)
"""

skill_plugin_retrieval_started = Signal()
"""
Sent when a SkillPlugin begins to retrieve its skill from the manifest's ``skillData.source``, which happens when the manifest is applied.

:param plugin: The SkillPlugin instance.
:param url: The skill source URL.

.. code-block:: python

    skill_plugin_retrieval_started.send(sender=self.__class__, plugin=self, url=url)
"""

skill_plugin_retrieved = Signal()
"""
Sent when a SkillPlugin has retrieved its skill.

:param plugin: The SkillPlugin instance.
:param url: The skill source URL.
:param skill_name: The skill's name, from its SKILL.md.
:param resource_count: The number of bundled files.
:param duration: The seconds that the retrieval took.

.. code-block:: python

    skill_plugin_retrieved.send(sender=self.__class__, plugin=self, url=url, skill_name="pdf", resource_count=4, duration=1.2)
"""

skill_plugin_retrieval_failed = Signal()
"""
Sent when a SkillPlugin cannot retrieve its skill, or the retrieved skill is invalid.

A GitHub api token that GitHub rejects is reported here, with the HTTP status in the error.

:param plugin: The SkillPlugin instance.
:param url: The skill source URL.
:param error: What went wrong. It never contains the GitHub api token.
:param duration: The seconds until the retrieval failed.

.. code-block:: python

    skill_plugin_retrieval_failed.send(sender=self.__class__, plugin=self, url=url, error="SKILL.md was not found", duration=0.3)
"""
