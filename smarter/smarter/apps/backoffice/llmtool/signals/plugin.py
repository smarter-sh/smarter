"""
The signals of the lifecycle of every plugin: creation, cloning, update, deletion, selection and calls.

The plugin itself sends them, except ``search_term_matched``, which the matching of search terms sends, and
``broker_ready``, which the manifest brokers send.

The receivers in :mod:`smarter.apps.backoffice.llmtool.receivers.plugin` log them.
"""

from django.dispatch import Signal

plugin_created = Signal()
"""
Sent when a plugin is created.

:param plugin: The plugin instance that was created.

.. code-block:: python

    plugin_created.send(sender=self.__class__, plugin=self)
"""

plugin_cloned = Signal()
"""
Sent when a plugin is cloned.

:param plugin: The plugin instance that was cloned.

.. code-block:: python

    plugin_cloned.send(sender=self.__class__, plugin=self)
"""

plugin_updated = Signal()
"""
Sent when a plugin is updated.

.. code-block:: python

    plugin_updated.send(sender=self.__class__, plugin=self)
"""

plugin_deleted = Signal()
"""
Sent when a plugin is deleted.

:param plugin: The plugin instance that was deleted.
:param plugin_meta: The plugin meta information.
:param plugin_name: The name of the plugin.

.. code-block:: python

    plugin_deleted.send(
        sender=self.__class__, plugin=self, plugin_meta=self.plugin_meta, plugin_name=plugin_name
    )
"""

plugin_deleting = Signal()
"""
Sent before a plugin is deleted.

:param plugin: The plugin instance that is about to be deleted.
:param plugin_meta: The plugin meta information.

.. code-block:: python

    plugin_deleting.send(sender=self.__class__, plugin=self, plugin_meta=self.plugin_meta)
"""

plugin_called = Signal()
"""
Sent when a plugin is called.

:param plugin: The plugin instance that was called.
:param inquiry_type: The type of inquiry made to the plugin.

.. code-block:: python

        plugin_called.send(
            sender=self.tool_call_fetch_plugin_response,
            plugin=self,
            inquiry_type=inquiry_type,
        )
"""

plugin_responded = Signal()
"""
Sent when a plugin responds.

:param plugin: The plugin instance that responded.
:param inquiry_type: The type of inquiry made to the plugin.
:param response: The response returned by the plugin.

.. code-block:: python

    plugin_responded.send(
        sender=self.tool_call_fetch_plugin_response,
        plugin=self,
        inquiry_type=inquiry_type,
        response=retval,
    )
"""

plugin_ready = Signal()
"""
Sent when a plugin achieves a ready state.

:param plugin: The plugin instance that is ready.

.. code-block:: python

    plugin_ready.send(sender=self.__class__, plugin=self)
"""

plugin_selected = Signal()
"""
Sent when a plugin is selected for use.

That is, when the Plugin
selection logic results in this Plugin being included in the set of Plugins
to be presented to the LLM for a given text completion request.

:param plugin: The plugin instance that was selected.
:param user: The user who selected the plugin (optional).
:param input_text: The input text provided to the plugin (optional).
:param search_term: The search term associated with the plugin selection (optional).

.. code-block:: python

    plugin_selected.send(
        sender=self.selected,
        plugin=self,
        user=self.user_profile.cached_user if self.user_profile else None,
        input_text=input_text,
        search_term=search_term,
    )
"""

search_term_matched = Signal()
"""
Sent when :func:`smarter.apps.backoffice.llmtool.nlp.does_refer_to` finds that a prompt refers to a search term.

Plugin selectors use it to decide whether to select a plugin, so this reports why each
plugin was selected, and how often each kind of matching (exact, typo tolerant, thesaurus)
succeeds.

:param prompt: The prompt, as given to does_refer_to().
:param search_term: The search term that the prompt refers to.
:param method: How it matched, a :class:`smarter.apps.backoffice.llmtool.nlp.MatchMethod`: exact, fuzzy or thesaurus.
:param matched_text: For thesaurus matches, the words of the prompt that matched, e.g. a synonym. Otherwise None.

.. code-block:: python

    search_term_matched.send(
        sender=does_refer_to,
        prompt="I want to buy an automobile",
        search_term="car",
        method="thesaurus",
        matched_text="automobile",
    )
"""

broker_ready = Signal()
"""
Sent when a broker achieves a ready state.

:param broker: The broker instance that is ready.

.. code-block:: python

    # a broker sends it once, from its ready property
    self.send_broker_ready(broker_ready)
"""
