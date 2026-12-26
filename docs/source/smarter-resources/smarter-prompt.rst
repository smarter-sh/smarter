Smarter Prompt
===============

Overview
--------

Smarter Prompt manages :py:class:`prompt sessions <smarter.apps.backoffice.prompt.views.detailviews.prompt_workbench_view.SmarterPromptSession>` and the
integration between the Smarter backend and the :doc:`ReactJS chat component <../smarter-framework/smarter-chat>`
used to manage sessions in the Smarter Chat HTML integration, as well as in the :doc:`command-line interface (CLI) <../smarter-framework/smarter-cli>`.

.. image:: /_static/resources/prompt.svg
   :alt: A conversation's messages, saved in order: 1. The person: Do you teach Python?. 2. The LLM calls a tool:
         Search the course catalogue. 3. The tool's result: Two courses found. 4. The LLM: Yes, we have two courses..
         5. Smarter's note: What it did for this prompt. What you can do with it: Continue it: The next prompt reads
         what was said before; Look into it: See each tool that was called, and what it returned; Let it go: Deleted
         after 90 days, or after the time you set.
   :width: 100%
   :class: img-bottom-margin

It is chiefly responsible for storing and retrieving :py:class:`prompt sessions
<smarter.apps.backoffice.prompt.models.Chat>` and messages in the database,
serving the :doc:`configuration object <prompt/example-config>` to the ReactJS
chat component, handling REST API :doc:`prompt requests
<prompt/example-request>`, serving :doc:`prompt responses
<prompt/example-response>`, and orchestrating the Smarter resources associated
with a session, including :doc:`Account <smarter-account>`, :doc:`LLMClient
<smarter-llmclient>`, and :doc:`Plugin <smarter-llmtool>`.

A session saves each message of its conversation once, when it is added: the person's messages, the LLM's
answers and tool calls, the tools' results and Smarter's notes. smarter-api writes the message to Redis, where the
session's next prompt reads it, and smarter-worker inserts it as a
:py:class:`~smarter.apps.backoffice.prompt.models.PromptMessage` row, numbered by its place in the conversation (see
:py:mod:`smarter.apps.backoffice.prompt.thread`). Each tool or plugin that a prompt used is saved as a
:py:class:`~smarter.apps.backoffice.prompt.models.PromptToolCall` or
:py:class:`~smarter.apps.backoffice.prompt.models.PromptPluginUsage` row. Smarter keeps these rows for
``SMARTER_PROMPT_HISTORY_MAX_AGE`` days, 90 by default
(:py:attr:`smarter_settings.prompt_history_max_age <smarter.common.conf.settings.llm.LLMSettings.prompt_history_max_age>`).
Celery Beat runs :py:func:`~smarter.apps.backoffice.prompt.tasks.history.purge_prompt_history` once a day, which
deletes a conversation whole once its newest message is older than that, the other rows that are older than that,
then the sessions that are older than that and have none left. A session that is still in use keeps its whole
conversation; one that has been idle for longer is deleted. The sessions of
:doc:`App Builder </smarter-framework/smarter-app-builder>` are permanent, and are kept for as long as their app is.


.. note::

  Smarter sessions are distinct from Smarter LLMClients. An LLMClient is a resource that defines the
  configuration of an llmclient, including its system prompt, plugins, and other settings. A session,
  by contrast, is an instance of a conversation with an llmclient, comprising the complete history of
  messages exchanged during that conversation.

  Smarter sessions originate in Smarter Prompt, are passed to the ReactJS component as part of the
  configuration object, and are stored as browser cookies, identified by a GUID-like string that,
  with a high level of certainty, uniquely identifies the session. Sessions are specific to the device
  and browser in which they were created; a session started on one device or browser cannot be
  continued on another.

Usage
-----

.. code-block:: bash

  # Deployed Smarter LLMClient
  curl -X POST https://stackademy-sql.3141-5926-5359.api.example.com/prompt/ \
    -H "Content-Type: application/json" \
    -d '{"messages": [{"role": "user", "content": "hello world"}]}'

  # Smarter platform api, by the LLMClient's id
  curl -X POST http://localhost:9357/api/v1/llm-clients/9/prompt/ \
    -H "Content-Type: application/json" \
    -H "Authorization: Token <YOUR-API-KEY>" \
    -d '{"session_key": "<SESSION-KEY>", "messages": [{"role": "user", "content": "hello world"}]}'

.. seealso::

    - :doc:`Smarter Chat <../smarter-framework/smarter-chat>`
    - :doc:`Smarter CLI <../smarter-framework/smarter-cli>`
    - :doc:`Smarter API <../smarter-framework/smarter-api>`
    - :doc:`Smarter Journal <../smarter-framework/developer-reference/smarter-journal>`
    - :doc:`Smarter Account <../smarter-resources/smarter-account>`
    - :doc:`Smarter LLMClients <../smarter-resources/smarter-llmclient>`
    - :doc:`Smarter LLMTool Plugins <../smarter-resources/smarter-llmtool>`


Technical Reference
-------------------

.. toctree::
   :maxdepth: 1


   prompt/example-config
   prompt/example-request
   prompt/example-response
   prompt/api
   prompt/budgets
   prompt/const
   prompt/content-choices
   prompt/experiments
   prompt/manifest
   prompt/models
   prompt/management
   prompt/signals
   prompt/tasks
   prompt/urls
   prompt/views
