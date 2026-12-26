Signals
=======

App Builder announces everything that it does with a Django signal: an operation when it starts, and again when it succeeds or
fails. Its receivers write each one to the log, so the log tells the whole story of an app. Every line starts with the app's
id: search for ``app 42:`` to follow app 42 from its first message to its removal. When App Builder starts its team, the line
names the orchestration run, and :doc:`the Orchestrator's own signals </smarter-resources/orchestrator/signals>` tell when each
LLMClient of the team started, and whether it succeeded.

The log lines are at level INFO, and failures at WARNING. The waffle switch ``log_llmclient`` turns the INFO lines on.

Live Events
-----------

A second set of receivers sends some of these signals, and some of the Orchestrator's and the prompts', to the web console's
page of the app, so that it changes as they happen. A receiver runs in the process that sent the signal, which is often a
Celery worker. It publishes a small event in Redis, and the web server that holds the owner's open page passes it on.
:doc:`ADR-055 </adr/055-live-events>` explains the design.

To send another signal to the page, add it to the receivers' table of announcements, with the part of the app that it
changes. An event has ids and statuses only, never a name, a path, a message or an error.

.. automodule:: smarter.apps.frontoffice.appbuilder.live.contract
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.frontoffice.appbuilder.live.receivers
    :members:
    :undoc-members:
    :show-inheritance:

Signals and Their Log
---------------------

.. automodule:: smarter.apps.frontoffice.appbuilder.signals
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.frontoffice.appbuilder.receivers
    :members:
    :undoc-members:
    :show-inheritance:
