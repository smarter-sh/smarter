Signals
=======

App Builder announces everything that it does with a Django signal: an operation when it starts, and again when it succeeds or
fails. Its receivers write each one to the log, so the log tells the whole story of an app. Every line starts with the app's
id: search for ``app 42:`` to follow app 42 from its first message to its removal. When App Builder starts its team, the line
names the orchestration run, and :doc:`the Orchestrator's own signals </smarter-resources/orchestrator/signals>` tell when each
LLMClient of the team started, and whether it succeeded.

The log lines are at level INFO, and failures at WARNING. The waffle switch ``log_llmclient`` turns the INFO lines on.

.. automodule:: smarter.apps.frontoffice.appbuilder.signals
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.frontoffice.appbuilder.receivers
    :members:
    :undoc-members:
    :show-inheritance:
