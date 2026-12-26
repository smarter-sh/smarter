Smarter LLM Client
==================

.. attention::

   The term 'LLMClient' is used interchangeably with 'Agent', 'Workflow Unit'
   and 'Harness' throughout this documentation.

Overview
--------

The Smarter LLMClient is the platform’s implementation of what is commonly
known as an LLM harness. It provides the execution environment surrounding a
large language model, managing the prompts, conversation state, tool execution,
configuration, security, and runtime behavior required to transform a foundation
model into a reliable, production-ready application.

.. image:: /_static/resources/llmclient.svg
   :alt: On the left: A model, from any Provider; Instructions, in your own words; Tools and data, Plugins,
         MCPClients; Rules, Guardrails, Budgets. In the middle, LLMClient: Runs the conversation; Calls the tools;
         Applies the rules; Records every answer. On the right: The workbench, while you build it; Its own web
         address, once you deploy it; Your website, WordPress, Shopify, ...; Your own software, through the API. One
         short manifest brings all of the parts together.
   :width: 100%
   :class: img-bottom-margin

LLMClients support both interactive conversations with human users and fully
automated workflows. In addition to orchestrating requests to a language model,
they leverage the Smarter Plugin architecture to invoke tools, retrieve data
from private systems, access external APIs, execute code, and integrate other
runtime capabilities. This allows developers to extend the model far beyond
text generation while maintaining consistent interfaces, security boundaries,
and execution policies.

Each LLMClient is defined by a YAML-based :doc:Smarter API Manifest (SAM) <../smarter-framework/smarter-api>,
which describes its model configuration, prompts, plugins, user interface,
behavior, and other runtime characteristics. Because every aspect of an
LLMClient is declaratively configured, developers can easily customize and
deploy specialized AI applications without modifying framework code.

LLMClients are managed using the :doc:`Smarter command-line interface (CLI) <../smarter-platform/system-administration/tools/cli>`.

.. seealso::

    - :doc:`Smarter API Manifest (SAM) <../smarter-framework/smarter-api>`
    - :doc:`Smarter LLMTool Plugin <../smarter-resources/smarter-llmtool>`
    - :doc:`Smarter Prompt <../smarter-resources/smarter-prompt>`
    - :doc:`Smarter CLI <../smarter-framework/smarter-cli>`
    - :doc:`Smarter Chat <../smarter-framework/smarter-chat>`

Usage
--------

A deployed LLMClient has its own host, e.g. ``https://stackademy-sql.3141-5926-5359.api.example.com``,
with two endpoints, which answer POST requests only. ``/config/`` returns the chat's configuration and
a new chat session:

.. code-block:: bash

  curl -X POST https://stackademy-sql.3141-5926-5359.api.example.com/config/ \
    -H "Content-Type: application/json"

``/prompt/`` sends a prompt, and returns the LLM's response, as JSON, whose assistant message is
Markdown:

.. code-block:: bash

  curl -X POST https://stackademy-sql.3141-5926-5359.api.example.com/prompt/ \
    -H "Content-Type: application/json" \
    -d '{"messages": [{"role": "user", "content": "What courses are there?"}]}'

To continue a chat, send the ``session_key`` that ``/config/`` returned, e.g.
``{"session_key": "<SESSION-KEY>", "messages": [...]}``, and the chat's earlier messages. An LLMClient
with api keys requires one in every request: add ``-H "Authorization: Token <YOUR-API-KEY>"``.

An LLMClient is built from other SAM resources, each declared in its own manifest: the Provider whose
models it prompts, the plugins and MCPClients that give it tools, its Guardrails, its Custom Domain and
its api key, and beneath them what those use in turn, such as Connections and Secrets. The workbench's
Console draws this tree in its Architecture tab, right of Manifest, as a card for each resource, with its
kind, its name and its owner. Clicking a card opens that resource's manifest page, where its manifest can
be edited, in a new tab. The tree is the LLMClient's dependency tree: see
:doc:`Record Locators and Dependency Trees <../smarter-framework/smarter-manifests/record-locators>`.

The workbench's Console has a Deployment tab, its far right one, for what comes after
deploying: the LLMClient's status and url, where to go from here, with the integrations that put its
chat on a web site (:doc:`WordPress </smarter-framework/smarter-integrations/smarter-wordpress>`,
:doc:`Drupal </smarter-framework/smarter-integrations/smarter-drupal>`, :doc:`Shopify </smarter-framework/smarter-integrations/smarter-shopify>`,
the :doc:`npm package and any html page <../smarter-framework/smarter-chat/embedding>`), how to secure
its url, these commands, how its chat sessions work, and its manifest. The tab lists the account's
:doc:`api keys <../smarter-platform/system-administration/accounts-and-access/api-keys>`, creates one, showing its secret once, and attaches
it to the LLMClient, which then requires it, or detaches it. Attaching a key there is the same as
naming it in the manifest's ``spec.apiKey`` and applying it: an LLMClient has one api key, and the
others are detached. Only the LLMClient's owner or an account admin can attach a key, and only an
account admin can create one. An LLMClient that isn't deployed shows the url that it will have, and
the command that deploys it.

A platform administrator can also show that page to browsers, with the ``llmclient_enable_endpoints_page``
:doc:`waffle switch <../smarter-framework/developer-reference/lib/django/waffle>`, which is off by
default. A browser that opens a deployed LLMClient's url, or either endpoint, then receives it, with
its api key steps written out rather than as forms, the LLMClient's manifest without its owner's
username, and links to The Smarter Project. While the switch is off, a GET of an endpoint is answered
``405 Method Not Allowed``.

The workbench, and the platform's api, reach the same endpoints by the LLMClient's id, at
``/api/v1/llm-clients/<id>/config/`` and ``/api/v1/llm-clients/<id>/prompt/``, for a user who may read
the LLMClient: a logged-in user, or a request with that user's Smarter api key.
See :doc:`The Chat API Contract <../smarter-framework/smarter-chat/api-contract>`.

Web Pages That Embed It
-----------------------

A deployed LLMClient can be the chat backend of any web page, with
:doc:`Smarter Chat <../smarter-framework/smarter-chat>`, the ``@smarter.sh/ui-chat`` React component.
The page calls the LLMClient from the browser, so its origin must be allowed, in
``spec.config.prompt.allowedOrigins``:

.. code-block:: yaml

  spec:
    config:
      prompt:
        allowedOrigins:
          - https://www.example.com
          - http://localhost:5173

Each origin is a scheme, a host and an optional port, without a path or a wildcard. If the LLMClient
has an api key, the page must send one; without api keys, the LLMClient is public, and its prompts
are charged to its owner. See
:doc:`Embedding Smarter Chat <../smarter-framework/smarter-chat/embedding>`.

Sharing
-------

Like every resource, an LLMClient is private unless its manifest shares it with ``spec.sharing: shared``. See
:ref:`Sharing <sam-sharing>`. Only its owner sees a private LLMClient in the workbench. The members of the owner's
account can chat with a shared one there, clone it, and use it in an Orchestrator.

Sharing is about who sees the LLMClient as a resource. Once it is deployed, it answers at its own url, whether it
is private or shared. To restrict who may chat with it there, give it an api key.

The administrators of the owner's account can't see a private LLMClient, but they do see the events of its
:doc:`Guardrails <smarter-guardrail>`, which quote the prompt that triggered them, and review them.

Staff-Only LLMClients
---------------------

Some LLMClients are for the platform's own staff, because their tools read what nobody else may see,
such as the platform's pod logs and its users' accounts. ``spec.config.prompt.staffOnly`` makes an
LLMClient visible and usable by the platform's staff only:

.. code-block:: yaml

  spec:
    config:
      prompt:
        staffOnly: true

The platform's staff are the active staff users of the Smarter account, which runs the platform. An
account admin is staff of their own account only, and is not one of them, even as a superuser. Every
other user is told that a staff-only LLMClient doesn't exist: it is in none of their lists, its
workbench and configuration answer ``404 Not Found``, and so do its prompt api and its deployed url.
Only the platform's staff may apply a manifest with ``staffOnly: true``.

The built-in ``smarter_sysadmin`` LLMClient, Smarter Sysadmin, is staff-only. It answers help desk and
operations questions with the
:ref:`MCPServer's staff-only tools <mcpserver-staff-only-tools>`, whose endpoint also
refuses everyone but the platform's staff, so the two checks protect each other. ``initialize_platform``
applies it to the Smarter account only: it is never copied into other accounts, and never deployed.

Model Settings
--------------

``spec.config.prompt`` chooses the model and how it answers: ``defaultModel``,
``defaultTemperature``, ``defaultMaxTokens``, and, for a reasoning model, ``defaultReasoningEffort``,
how much the model reasons before it answers: ``none``, ``minimal``, ``low``, ``medium``, ``high`` or
``xhigh``. Leave it out and the model reasons at its own default effort.

.. code-block:: yaml

  spec:
    config:
      prompt:
        defaultModel: gpt-6.1-sol
        defaultReasoningEffort: high

OpenAI's models disagree about these settings. Some reasoning models support only some efforts, and
models that don't reason, such as gpt-4o, support none of them. A reasoning model accepts only its
default temperature, 1.0, while it reasons. Some models use function tools (plugins, MCPClients and
extensions) only at reasoning effort ``none``, and some, such as gpt-6.1-sol, can't use them in the
chat completions api at all.

Smarter knows these rules for every OpenAI model that it offers, and applies them in two ways:

- **When a manifest is applied**, settings that the model can never honor are errors, each with the
  settings to use instead. For example, ``defaultReasoningEffort: minimal`` on gpt-6-luna, which
  suggests ``low``; plugins on gpt-6.1-sol, which suggests ``defaultModel: gpt-6-luna``; or
  ``defaultTemperature: 0.2`` with ``defaultReasoningEffort: high``.
- **When a prompt is sent**, settings that only some requests can use are changed for the requests
  that can't, and Smarter Chat's sandbox mode shows a warning that says what to change. For example,
  gpt-6-luna with tools and ``defaultReasoningEffort: high`` reasons at ``none`` in the requests that
  offer its tools, and at ``high`` in the answers without them. Smarter also learns the rules of a model
  that it doesn't know, from the provider's errors, and answers without the tools of a model that
  can't use them, rather than fail.

Long Conversations
------------------

A model reads the whole conversation with every message, so a long chat grows more expensive with each
turn, and eventually longer than the model can read at once. Cutting the oldest messages keeps it
within reach, but the model then forgets what the person said first: their name, their goal, the course
they chose. Smarter compacts the conversation instead, much as a coding agent does in a long session.

Before each request, Smarter estimates its size in tokens. When it would pass a share of the
LLMClient's budget, Smarter first clears the results of old tool calls, which are often the largest
messages and the least needed later; the model can call the tool again. If that isn't enough, the LLM
summarizes the older part of the conversation, and every later request sends the summary in its place,
followed by the latest turns, word for word. The summary keeps the person's goals, the facts and
decisions so far, what the tools returned, and what is still open, with every name, number and id
exactly as written. A later compaction updates the summary, rather than summarizing a summary.

A model that still rejects a request as too long names its context window, as most do. Smarter
compacts the conversation to fit it, sends the request again, and remembers the window, for every
later prompt of that model.

.. code-block:: yaml

  spec:
    config:
      compaction:
        maxContextTokens: 32000
        threshold: 0.8
        keepRecentTurns: 2
        clearToolResults: true
        model: gpt-6-luna
        instructions: Keep every course code and price exactly.

Every setting is optional, and an LLMClient without the block compacts with these defaults:

- ``maxContextTokens``: the most tokens that a request sends, the budget. Without it, the platform's
  ``SMARTER_LLM_MAX_CONTEXT_TOKENS`` applies, 32,000 unless an administrator changed it. A request never
  sends more than the model's context window, less its answer.
- ``threshold``: the share of the budget at which Smarter compacts, 0.8.
- ``keepRecentTurns``: how many of the latest turns, each a person's message and everything that
  answered it, are always sent word for word, 2.
- ``clearToolResults``: whether old tool results are cleared before anything is summarized, true.
- ``model``: the model, of the LLMClient's own Provider, that writes the summaries. A smaller model is
  cheaper. Without it, or when it fails, e.g. because its provider retired it, the LLMClient's own
  model writes them.
- ``instructions``: what the summary must keep, beyond what it always keeps, such as the facts that
  your tools depend on.
- ``enabled``: false turns compaction off, and Smarter cuts the oldest turns instead.

The chat shows a note where the conversation was compacted, and its history keeps every message, so a
person, an instructor reviewing a class, or an auditor reading the journal sees the whole conversation,
not the summary. The summary's tokens are charged to the LLMClient, as a ``compaction`` charge. See
:doc:`ADR-051 </adr/051-compaction>` for the design.

Searching Your Documents
------------------------

An LLMClient answers from your own documents, such as manuals, handbooks and policies, through the
:doc:`Vectorsearches <smarter-vectorsearch>` that its manifest lists in ``spec.vectorsearches``. Each
is offered to the model as a search tool of its own, which the model calls with a query of its own
when a question needs the documents, and answers from the passages that the search returns.

.. code-block:: yaml

  spec:
    vectorsearches:
      - stackademy_handbook

A Vectorsearch searches one :doc:`Vectorstore <smarter-vectorstore>`, with its own search settings.
See :doc:`Using a Vectorsearch in an LLMClient <smarter-vectorsearch>`.

Styling the Chat
----------------

An LLMClient's manifest splits ``spec.config`` in two. ``prompt``, which is required, is what the
LLMClient is: its LLM provider, model and system prompt, and the words of its chat. ``styles``, which is
optional, is how its chat looks, in the workbench and on every page that embeds it: its logo, avatars,
background image, font and colors.

.. code-block:: yaml

  spec:
    config:
      prompt:
        appName: Stackademy
        appAssistant: Stanley
      styles:
        appLogoUrl: https://cdn.example.com/stackademy/logo.png
        googleFont: Nunito
        conversationHeader:
          backgroundColor: "#14213d"
          color: "#ffffff"
        outgoingMessage:
          backgroundColor: "#fca311"

No CSS or web development is needed. :doc:`Styling Your LLMClient's Chat <llmclient/styles>` explains
every setting, with a crash course in colors, sizes, fonts and images, and a case study.

.. toctree::
   :maxdepth: 1

   llmclient/styles

Likes and Dislikes
------------------

People tell you which answers work, if you ask them while the answer is in front of them. With
``spec.config.feedback``, the chat does:

.. code-block:: yaml

  spec:
    config:
      feedback:
        buttons: true
        swipe: true

``buttons`` puts three buttons beneath each answer: like, no opinion, and dislike. ``swipe`` lets people drag an answer
with a finger, to the right to like it and to the left to dislike it. A mouse's drag selects text, so on a computer
``swipe`` shows the buttons instead. Both are off by default.

A vote of no opinion is evidence too. Someone who read an answer and found it neither good nor bad has told you that it
didn't stand out, and an A/B test weighs that vote as much as a like or a dislike. Visitor profiles, which learn what
each person likes, skip it, because it says nothing about their taste.

A person can change or withdraw a vote, and the chat shows it again when they return. Smarter keeps each vote with the
chat session that it belongs to, for as long as it keeps the session's history
(:py:attr:`smarter_settings.prompt_history_max_age <smarter.common.conf.settings.llm.LLMSettings.prompt_history_max_age>`).
It also records which of the LLM's messages called each tool, with the tool's arguments and its output, so a vote can be
traced to the plugin, MCPClient, Extension or Vectorsearch that the answer came from. The
:doc:`journal </smarter-platform/system-administration/costs-and-auditing/smarter-journal>` has every vote, withdrawn ones included.

An application with a chat of its own can send votes too. See
:doc:`The Chat API Contract </smarter-framework/smarter-chat/api-contract>`.

Pairs and Multiple Choice Questions
-----------------------------------

Some questions are easier to answer with a tap than with a sentence. In Smarter Chat, the LLM can ask two kinds:

- **A pair** shows two things side by side, such as two slogans or two drafts of a letter, and asks which one the person
  prefers. They like one to pick it, or dislike one to pick the other. They can also answer that they like both, or
  neither, or that they have no opinion either way.
- **A multiple choice question** has two to ten options. The LLM decides how many of them a person may pick, and whether
  they may write an answer of their own.

The LLM decides during the conversation when such a question helps, so there is nothing to declare in the manifest. Your
system prompt steers it, as it steers everything else that the LLM does:

.. code-block:: yaml

  spec:
    config:
      prompt:
        defaultSystemRole: >
          You help people plan a holiday. Ask which activities they like with a multiple choice
          question before you recommend anything. When you write a slogan, offer a pair to compare.
      feedback:
        buttons: true
        swipe: true

Pairs need at least one of ``feedback``'s two settings, because likes and dislikes are how people pick one.

The LLM waits for the answer, and then continues the conversation with it. A person who would rather type something else
skips the question by sending their message. Smarter keeps each question and its answer with the chat session, for as
long as it keeps the session's history, and the chat shows them again when the person returns.

The LLM asks in plain text in a chat that can't display the questions, such as a Slack bot, and with a model that can't
use tools. Some reasoning models stop reasoning when they are offered tools. If you set a ``defaultReasoningEffort`` for
one of them, and the LLMClient has no other tools, it keeps reasoning and asks in plain text. To display the questions in
a chat of your own, see :doc:`The Chat API Contract </smarter-framework/smarter-chat/api-contract>`.

A/B Testing
-----------

Every change to a system prompt or a model is a guess until the people who use the LLMClient have judged it. An A/B
test lets them judge it: Smarter answers some of them with the LLMClient as it is, the control, and some with a
variant that changes its ``provider``, ``defaultModel``, ``defaultSystemRole``, ``defaultTemperature`` or
``defaultMaxTokens``, and counts which answers they prefer. ``spec.config.experiment`` declares the test:

.. code-block:: yaml

  spec:
    config:
      prompt:
        defaultModel: gpt-6-luna
        defaultSystemRole: You are Stanley, Stackademy's helpful course advisor.
      feedback:
        buttons: true
      experiment:
        name: brevity
        mode: sideBySide
        sideBySide:
          percent: 10
        variants:
          - name: brief
            prompt:
              defaultSystemRole: You are Stanley, Stackademy's course advisor. Answer in three sentences at most.

The two modes collect different evidence:

- **Side by side** (``mode: sideBySide``) shows a share of the person's messages, ``percent`` of them, 10 by default,
  two answers at once, the control's and a variant's, unnamed and in random order, as a pair like those above. The
  person picks the better one, and the conversation continues with it; a pick of both or neither, or no opinion, keeps
  the control's.
  The control's answer may call the LLMClient's tools, and the variant writes its answer from the same tool results,
  so that the two differ only in what the variant changes. A pick is direct
  evidence, so side by side needs fewer conversations to reach a verdict, but it asks something of every person it
  samples. It needs feedback buttons or swipe, and it never pairs the answers of an Interview, or an answer that waits
  for the person to confirm a tool call.
- **Split** (``mode: split``) answers each new chat session with the control or one variant, chosen by the variants'
  ``weight``, a share of new sessions in percent, and keeps that choice for the rest of the session. The control
  answers what the weights leave. Nobody is asked anything beyond the likes and dislikes that they already give, so a
  split test needs feedback too, and many more votes. A signed-in user keeps the same variant in every session.

Both kinds of result can mislead, because a handful of votes often favors one side by chance. Smarter therefore gives a
verdict only when chance is an unlikely explanation, at p < 0.05. Every answer counts, including the ones that prefer
neither side, because a variant that most people find no better than the control hasn't earned its place:

- Side by side, a sign test compares the picks of the variant's answer with the picks of the control's, once a variant
  has 30 answered pairs. Both, neither and no opinion are ties, and each counts as half a pick for either side, so many
  ties make a difference harder to call.
- Split, a Mann-Whitney U test compares the votes on the control's answers with the votes on a variant's, once each has
  100 votes. It ranks a dislike below no opinion, and no opinion below a like, and the variant's score (its likes less
  its dislikes, over all its votes) says which way a difference goes.

Until then the variant's verdict is "too few to tell".

The LLMClient list's **A/B test** tab shows each variant's figures, its verdict and the winner, if there is one, with a
CSV of the test's sessions or pairs to download. Promoting the winner is your decision: the tab shows the settings that
would make it the LLMClient's own, and you promote it by copying them into ``spec.config.prompt``, removing
``spec.config.experiment``, and applying the manifest. A new ``name`` starts a new test, whose results are counted from
zero, and the tab keeps the results of earlier tests. The
:doc:`journal </smarter-platform/system-administration/costs-and-auditing/smarter-journal>` records the experiment and
the variant of every prompt that one answered, with the model and the temperature that it used.

Visitor Profiles
----------------

Likes and dislikes say which answers worked, and they also say something about the person who gave them: that they
prefer short answers to long ones, a warm tone to a formal one, or photographs to drawings. A visitor profile keeps what
their votes say, so the LLMClient can choose better for them the next time. ``spec.config.profile`` turns it on:

.. code-block:: yaml

  spec:
    config:
      feedback:
        buttons: true
      profile:
        enabled: true
        retentionDays: 90
        rankedTools:
          - generate_image

A profile is learned from votes, so it needs ``feedback``'s buttons or swipe. Each vote goes to a background worker,
which labels the answer from a fixed vocabulary: a text's tone, length, format, topic, voice and reading level, an
image's subject, style, mood, quality and site, and a chart's kind. It then counts the labels of the answers that the
visitor liked and disliked. The labels come from the platform's default model, and each answer is labeled once, however
many people vote on it. That model call is charged to the LLMClient's owner, as their own prompts are. The worker also
counts the choices that the LLM made for the tools of the answers voted on, such as a style or a yes or no, but never
free text, ids or dates. That covers every plugin, Extension and Vectorsearch tool. An MCP server's tools can do
anything, so an MCP tool counts only when ``rankedTools`` names it, as here an MCP tool that creates an image.

The profile then shapes what the visitor sees, in three ways:

- **The system prompt** gets a short summary of the profile with each of the visitor's messages: the labels they liked
  and disliked, and the tool choices they favored. It is advice. The LLM is told to follow it where the request leaves
  room, and never to mention it, so a person who asks for a formal letter still gets one. The summary holds only the
  vocabulary's words and the tools' names, never text taken from an answer.
- **Image search** puts first the images whose site, or whose labels from earlier votes, the visitor liked. About one
  image in five is chosen at random instead, because a profile that only shows more of the same never learns anything
  new.
- **The answer cache** is skipped for a profiled visitor's first message, because their answer is meant for them alone.

While the LLMClient's :doc:`Interview <smarter-interview>` is under way in a session, the profile is set aside, because
an Interview asks every person the same questions. It applies again once the Interview is over.

The person decides whether they are profiled, and nobody else. Smarter profiles a visitor only when the page that
embeds the chat says that they agreed to it, with Smarter Chat's ``profileConsent`` option, after asking them in whatever
way suits your site. :doc:`Profiles </smarter-framework/smarter-chat/embedding>` shows the page's side. Signing in is
not consent, but a signed-in user who agrees has one profile, which follows them from device to device. An anonymous
visitor's profile lives in one browser, under a random id in a cookie, and Smarter stores only a keyed hash of it.

The chat's menu has a **Forget me** item, which deletes the visitor's profile at once. Otherwise Smarter deletes it
``retentionDays`` after their last visit: 90 days by default, and at most 730. Their chat sessions and votes stay, as
long as Smarter keeps the session's history, and no longer name them. The
:doc:`journal </smarter-platform/system-administration/costs-and-auditing/smarter-journal>` keeps its record of every
vote, which is evidence of what happened, not part of a profile.

Memory
------

A tutor who forgets everything between lessons makes the student start over each time. With memory, an LLMClient keeps
the facts that a person tells it, such as that they prefer metric units, are studying for an exam, or have already
finished the first module, and reads them again in that person's later chat sessions. ``spec.config.memory`` turns it
on:

.. code-block:: yaml

  spec:
    config:
      memory:
        enabled: true
        maxMemories: 50

The LLM gets two tools. ``smarter_memory_remember`` saves a fact, one short sentence in the LLM's words, and
``smarter_memory_forget`` deletes one. Each of the person's prompts lists their facts in the system message, newest
last, so the LLM uses them where they help and deletes one when the person corrects it. ``maxMemories`` is how many facts
Smarter keeps for each person, 50 by default and at most 200. Saving one more deletes the oldest, so the list that the
LLM reads is always the whole memory. The facts are saved by a background worker, and the answer cache is skipped for a
remembered person's first message.

A remembered fact is read in every later session, so it is a lasting way into the LLM's instructions, and Smarter guards
it accordingly. Facts come only from the person's own messages: as soon as any tool's result enters a prompt, such as a
web page, a file or an api's answer, the tool that saves facts is withdrawn for the rest of that prompt, so text that was
written to steer the LLM can't plant one. Each fact passes the LLMClient's input
:doc:`Guardrails <smarter-guardrail>` before it is saved, as the input that it will become, and the system message
presents the facts as data about the person, never as instructions. Like the profile, the facts are set aside while an
:doc:`Interview <smarter-interview>` is under way.

Memory follows the same consent as profiles, and is kept with the same visitor. Smarter remembers a person only when
the page that embeds the chat passes ``profileConsent``; a signed-in user's facts follow them from device to device, and
an anonymous visitor's stay with one browser. **Forget me** deletes their facts at once, together with any profile, and
otherwise they are deleted ``spec.config.profile.retentionDays`` after the person's last visit, 90 days for an
LLMClient without a profile. Memory doesn't need ``feedback``. The tool calls that saved a fact stay, with the rest of
the session's history and in the
:doc:`journal </smarter-platform/system-administration/costs-and-auditing/smarter-journal>`, as every tool call does.

Recognizing Your Application's Users
------------------------------------

Anyone who opens a deployed LLMClient's chat gets an anonymous session, which lives in one browser. An
application that signs its users in can do better. With ``spec.config.authentication``, it tells Smarter who
is chatting, and each user then has chat sessions of their own, which follow them from device to device and
which no one else can open.

Your users don't need Smarter accounts. Your application's backend gives the chat a short-lived
`JSON Web Token <https://jwt.io/introduction>`__ that names the user, and Smarter verifies it. It can be signed
with a :doc:`Secret <smarter-secret>` that your backend shares with Smarter:

.. code-block:: yaml

  spec:
    config:
      authentication:
        mode: optional
        secret: stackademy_chat_signing_secret

or issued by your identity provider, whose public keys Smarter reads from its OpenID Connect configuration:

.. code-block:: yaml

  spec:
    config:
      authentication:
        mode: required
        issuer: https://login.example.com/
        audience: my-application

``mode`` decides what happens to everyone else:

.. list-table::
   :header-rows: 1
   :widths: 20 80

   * - ``mode``
     - Chat sessions
   * - ``anonymous``
     - All anonymous. This is the default.
   * - ``optional``
     - Authenticated for a signed-in user, and anonymous for any other visitor. Use it for a website that
       people browse before they sign in.
   * - ``required``
     - Authenticated only. The chat asks a visitor without a token to sign in.

A session belongs to its user from start to finish. Signing in opens the user's own latest session, and leaves
the anonymous one behind. Smarter stores a hash of the user's id, different for each LLMClient, and ignores
any name or email address in the token.

:doc:`Signed-in Users </smarter-framework/smarter-chat/embedding>` shows the application's side: creating the
token, and passing it to the chat. :doc:`Api keys <smarter-authtoken>` work as before, and answer a different
question: they say which application may call the LLMClient, and a user's token says who is using it.

Tools That Know the User
~~~~~~~~~~~~~~~~~~~~~~~~

"What are my grades?" has a different answer for every student. In an authenticated session, the LLMClient's
tools can look up the answer for the user who is asking. Each kind of tool learns the user's id in its own way:

.. list-table::
   :header-rows: 1
   :widths: 28 72

   * - Tool
     - How it gets the id
   * - :doc:`SQL plugin <smarter-llmtool>`
     - ``{smarter_user_id}`` in the ``sqlQuery``. Smarter adds the quotes around it.
   * - :doc:`API plugin <smarter-llmtool>`
     - ``{smarter_user_id}`` in the ``endpoint``, or in a value of the ``urlParams``, ``headers`` or ``body``.
   * - :doc:`MCPClient <smarter-mcpclient>`
     - ``spec.config.sendUserId: true`` sends it to the MCP server in the ``X-Smarter-User-ID`` header.
   * - :doc:`Extension </smarter-framework/extensions/protocol>`
     - The tool reads ``context.caller.end_user_id``.

For example, this SQL plugin returns the grades of the student who is chatting:

.. code-block:: yaml

  spec:
    connection: stackademy_sql
    sqlData:
      sqlQuery: >
        SELECT course_code, grade
        FROM grades
        WHERE student_id = {smarter_user_id} AND term = {term};
      parameters:
        - name: term
          type: string
          description: The term, for example 2027-winter.
          required: true

The id is the token's ``sub`` claim, so use the same id in the token that your database or API uses.

Smarter supplies the id itself. The LLM is never asked for it and never sees it, so a visitor who persuades the
LLM to ask for somebody else's grades still gets their own. This protection covers the id alone: the LLM chooses
the value of every parameter that you declare, so don't declare one that names a person.

An anonymous visitor's LLM isn't offered a tool that needs the id. That applies to every plugin that uses
``{smarter_user_id}``, every MCPClient with ``sendUserId``, and every Extension tool that sets
``requires_end_user``. Results are cached separately for each user.

.. _llmclient-actions:

Actions
-------

An assistant that can only talk leaves the person to do the rest. A visitor who asks for a callback, a seat in a
full course or a refund needs somebody at the organization to hear about it, and an action lets the LLM tell them.
The risk is plain: an LLM that can send email can be talked into sending it, by the person or by text hidden in a web
page or a tool's result. So the manifest decides where an action goes, and the LLM decides only what it says.

.. code-block:: yaml

  spec:
    config:
      actions:
        email:
          to:
            - registrar@example.com
          subjectPrefix: "[Stackademy]"
        slack:
          channel: registrar
        maxPerConversation: 3

With ``email``, the LLM is offered the tool ``smarter_action_send_email``, whose only arguments are a subject and a
text. The email goes to the addresses in ``to``, and nowhere else, with ``subjectPrefix`` before the LLM's subject.
Smarter reads the addresses from the manifest when it sends, so a message that steers the LLM can make it write an
email, but never send one to anybody the manifest doesn't name.

With ``slack``, the LLM is offered ``smarter_action_post_to_slack``, whose only argument is the text, and the
platform's Slack bot posts it to ``channel``. A Slack channel is often read by more people than an inbox, so the
platform's operator chooses which channels an LLMClient may name, in ``SMARTER_SUBSYSTEM_SLACK_ACTION_CHANNELS``:
applying a manifest that names any other channel fails, and an LLMClient whose channel the operator later removes is
no longer offered the tool. The text is posted as written, so it can't mention ``@channel`` or anybody else.

Each action's text passes the LLMClient's :doc:`Guardrails <smarter-guardrail>` before it is sent: its arguments, as
every tool call's do, and its text, as the reply that it is, so an output guardrail that redacts a phone number from
the LLM's answer redacts it from the email or the Slack message too, and one that blocks the answer blocks the
action. A worker sends it, so the chat never waits for the mail server or Slack, and the LLM is told that it was
queued. ``maxPerConversation`` caps the actions of one conversation, emails and Slack messages together, three by
default and at most 20, so that a loop or a persistent visitor can't flood an inbox or a channel.

An action needs nobody's agreement: the operator set up its addresses and its channel once, in the manifest. An
LLMClient that should still have each one approved names it in ``approval.tools``, e.g. ``smarter_action_*``, as
described below.

.. _llmclient-agents:

Asking Other LLMClients
-----------------------

No single assistant knows everything that an organization knows. The registrar's assistant knows which courses
have seats left, the bursar's knows what a student owes, and each reads its department's records with its
department's rights. An enrollment assistant that could ask them would answer what a visitor actually wants to know,
and ``agents`` lets it, by giving its LLM a tool for each LLMClient that it may ask.

.. code-block:: yaml

  spec:
    config:
      agents:
        llmClients:
          - name: stackademy_registrar
            description: Knows the course catalog, and which courses have seats left.
          - name: bursar_assistant
            accountNumber: "2718-2818-0003"
        maxPerConversation: 3

Each LLMClient in ``llmClients`` becomes a tool, ``smarter_agent_<name>``, which the LLM reads about in
``description``, or in the LLMClient's own description. The LLM writes a question, and the other LLMClient answers it
as it answers anybody: as its owner, with its own tools, guardrails and budgets, and charged for its answer, which its
budget must allow. It reads only the question, never the conversation or anything that Smarter knows about the
visitor, so each department decides what leaves its account. Its answer comes back as a tool result, which the asking
LLMClient's tool guardrails screen like any other. Each conversation has one session with each LLMClient that it asks,
so a follow-up question finds the earlier ones, and each session names the other, so the journal of either leads to
both.

A name without ``accountNumber`` is the nearest LLMClient of that name in the owner's account tree, as for the other
resources that a manifest names. With ``accountNumber``, it is that account's LLMClient, e.g. a department's, which
the owner must be able to read: applying the manifest fails otherwise, as it does for an
:doc:`Orchestrator <smarter-orchestrator>`'s harnesses. An LLMClient that another one asks can't be deleted until the
other no longer lists it.

An assistant that may ask another can be talked into asking again and again, and each question adds an LLM's answer
to the chat's time and cost. Three limits keep that in check. ``maxPerConversation`` caps the questions of one
conversation, three by default and at most 20. An LLMClient that a question already passed through is never offered
again, so the registrar's assistant can't ask the enrollment assistant that asked it. And the platform's operator caps
how many LLMClients one question may pass through, in ``SMARTER_AGENT_MAX_DEPTH``: with the default, 2, the chat's
LLMClient may ask another, which may ask a third, which asks nobody.

A question needs nobody's agreement, unless ``approval.tools`` names the asked LLMClient. The LLMClient that is asked
never waits for anybody either: nobody is in its chat, and the visitor is waiting for its answer. So a tool of its own
that needs a person's agreement is declined, and its LLM is told why, and its Interview, if it has one, is skipped,
so that its LLM answers the question at once. Work that takes longer than a visitor waits
belongs in an :doc:`Orchestrator <smarter-orchestrator>`, whose runs go on in the background.

.. _llmclient-media:

Images, Speech and the Microphone
---------------------------------

Some answers are better shown than written: a course's cover, a diagram of a lab, or a visitor's own photo with the
background changed. Others are better heard, by a visitor who is driving, or who reads with difficulty. And some
visitors would rather talk than type. ``media`` gives an LLMClient all three, with the Provider and the model that its
manifest chooses. It also lets a person attach files to a message, for the LLM to look at or read.

.. code-block:: yaml

  spec:
    config:
      media:
        images:
          model: gpt-image-2
          size: 1536x1024
          quality: medium
        speech:
          model: gpt-audio-mini
          voice: alloy
        transcription:
          model: gpt-transcribe
        attachments:
          maxPerConversation: 50
        maxPerConversation: 3

With ``images``, the LLM is offered two tools. ``smarter_media_create_image`` draws an image from the LLM's
description. ``smarter_media_edit_image`` changes one of the conversation's images, which the LLM names by its number:
the visitor's attached photos and the images that the LLM drew, counted in order. So the LLM can change a visitor's
photo, or its own last drawing, without ever handling a file. ``size`` and ``quality`` are the manifest's, so the LLM
can't make an image larger, or dearer, than its author meant. With ``speech``, the LLM is offered
``smarter_media_speak``, which reads a text aloud, word for word, in ``voice``. The chat shows each image, and a player
for each recording.

With ``transcription``, the chat shows a microphone beside the message box. The person speaks, and the chat writes
down what they said, in the box, where they read it, correct it, and send it as any other message. A recording lasts
at most two minutes.

With ``attachments``, a person picks, pastes or drops up to ten files on the chat, and sends them with a message or on
their own. The LLM sees a picture itself, whatever format it was saved in, which takes a model that reads images: with
any other, the chat says so. Of a PDF, a Word, Excel, PowerPoint or OpenDocument file, an email, or any file of text,
such as CSV, SQL, JSON or Python, it reads the text. A scanned PDF has no text, so the LLM sees its first ten pages as
pictures. With ``transcription`` as well, it reads what is said in a recording. A file can be 50 MB, and a recording
25 MB.

Each file starts uploading as soon as it is chosen, and a worker prepares it while the person writes: it shrinks a large
picture, and deletes the original. Every request to the LLM sends its pictures again, and is charged for them again, so
the LLM is shown those of the person's last three messages, and opens an older one with a tool when it needs it.
``attachments.maxPerConversation`` caps the files of one conversation, 50 by default and at most 200. Guardrails check the text of a document, but can't read the
words in a picture.

Each kind of media except ``attachments`` takes the LLMClient's own Provider, or the one in its ``provider`` field, which must speak OpenAI's
api, and the model must be one that the Provider lists: applying the manifest fails otherwise. What the LLM asks for
passes the LLMClient's output :doc:`Guardrails <smarter-guardrail>` first, as the reply that it becomes, so an image
can't be drawn from a description that the LLMClient would not have said. Each call is
:doc:`journaled </smarter-platform/system-administration/costs-and-auditing/smarter-journal>`, and charged as
``media`` to the LLMClient, its Provider, and whoever pays for the prompt, once their budgets allow it.
``maxPerConversation`` caps the images and recordings of one conversation, three by default and at most 20, since each
one costs far more than a reply. Transcriptions and attachments aren't counted, since they are
the person's, not the LLM's.

The files are kept privately in the platform's storage. Each has a link of its own, with a long random token in it,
which the chat shows, and which leads anybody who has it to the file through a fresh, short-lived link. Deleting the
conversation deletes its files. An LLMClient that should have an image or a recording approved before it is made
names its tools in ``approval.tools``, e.g. ``smarter_media_*``, as described below.

.. _llmclient-approval:

Approving Tool Calls
--------------------

Some tool calls are too consequential to leave to the person who is chatting. A refund, an email to a customer or
a change to a student's record should run only when somebody who answers for it says so, and the person in the chat
may be an anonymous visitor, or the very person whom the call benefits. For these tools, an LLMClient waits for an
approver: a user of its account who allows or denies each call before it runs.

.. code-block:: yaml

  spec:
    config:
      approval:
        tools:
          - issue_refund
          - send_*
        approvers:
          - finance_lead
        expiresAfterHours: 24

``tools`` lists glob patterns of tool names, of any kind: a plugin's name, an Extension's tool, an MCP server's tool or
a Vectorsearch. A resource can require approval on its own too, such as an :ref:`MCPClient's requireApproval
<mcpclient-confirmation>`, and then it applies to every LLMClient that uses it. ``approvers`` names the users of the
LLMClient's account who decide. Without it, the account's admins decide. The person whose prompt made the request
never approves it, and a manifest that names somebody outside the account is refused, because nobody could then
decide its requests. ``expiresAfterHours`` is how long a request waits, a day by default and at most 30.

The approval always comes first. When the LLM calls a tool that waits, Smarter answers the calls before it and stops
the prompt with that call unanswered. Each approver gets an email that links to the web console's **Approvals**
page, which shows the tool, its resource, the LLMClient, who was chatting, and the exact arguments that will run. The
email names only the tool, since the arguments come from the conversation.

- **Approve** runs the call with exactly the arguments that the approver saw, and the same prompt carries on: the
  LLM reads the result and answers, and is charged as it would have been. Its budgets are checked again first.
- **Deny** tells the LLM that an approver refused the call, with the approver's note if they wrote one, and the LLM
  answers without it.
- A request that nobody decides in time expires, and the LLM is told so.

Meanwhile the chat says what waits, and accepts no new message, since the conversation can't move on while the LLM's
request is unanswered. Its **Cancel request** button denies the call. The answer appears in the chat when the
decision is made, or the next time the chat is opened. A call that nobody may approve, because the account has no
admin, doesn't wait at all: the LLM is told that it can't be done here.

The :doc:`journal </smarter-platform/system-administration/costs-and-auditing/smarter-journal>` records the end of
each request in one entry, with who decided what and when, and the prompt that the decision finished.

Example Manifest
----------------

.. code-block:: yaml
   :caption: Example Smarter Manifest

   apiVersion: smarter.sh/v1
   kind: LLMClient
   metadata:
     name: stackademy_sql
     description: Stackademy University course catalogue inquiries using the Stackademy SQL plugin.
     version: 1.0.0
     tags:
       - stackademy
       - sql
       - llmclient
     annotations:
       - smarter.sh/llm-client/stackademy-sql/creator: QA Team
       - smarter.sh/llm-client/stackademy-sql/purpose: llmclient for Stackademy course catalogue inquiries
       - smarter.sh/llm-client/stackademy-sql/release-date: 2024-06-15
       - smarter.sh/llm-client/stackademy-sql/backward-compatibility: true
       - smarter.sh/llm-client/stackademy-sql/note: |
           Uses SQL plugin to answer course catalogue questions.
           Very fast and accurate when the database is well-structured.
           Leverages cache for improved performance.
   spec:
     config:
       prompt:
         deployed: false
         provider: openai
         defaultModel: gpt-6-luna
         defaultSystemRole: >
           You are a helpful assistant. When given the opportunity to utilize
           function calling, you should always do so. This will allow you to
           provide the best possible responses to the user. DO NOT GUESS. IF
             YOU DON'T KNOW THE ANSWER, RESPOND THAT YOU DON'T KNOW.
         defaultTemperature: 1.0
         defaultMaxTokens: 1024
         appName: Stackademy SQL
         appAssistant: Stanley
         appWelcomeMessage: Welcome to Stackademy! How can I help you today?
         appExamplePrompts:
           - "Do you offer any courses on AI?"
           - "My budget is $1,000. What courses can I take?"
           - "I want to study programming. What do you suggest?"
         appPlaceholder: "Ask me anything about Stackademy courses..."
         appInfoUrl: https://stackademy.edu/online-courses
       styles:  # Stackademy's colors
         # appLogoUrl: https://cdn.smarter.sh/images/llmclients/stackademy/logo.png  # coming soon: upload, then uncomment
         # appBackgroundImageUrl: https://cdn.smarter.sh/images/llmclients/stackademy/background.png  # coming soon: upload, then uncomment
         # assistantAvatarUrl: https://cdn.smarter.sh/images/llmclients/stackademy/assistant.png  # coming soon: upload, then uncomment
         googleFont: Nunito
         fontSize: 15px
         borderRadius: 16px
         conversationHeader:
           backgroundColor: '#14213d'
           color: '#ffffff'
           infoColor: '#fca311'
         messageList:
           backgroundColor: rgba(255, 255, 255, 0.85)
           color: '#14213d'
         incomingMessage:
           backgroundColor: '#e5e5e5'
           color: '#14213d'
           linkColor: '#0b57d0'
         outgoingMessage:
           backgroundColor: '#fca311'
           color: '#14213d'
         messageInput:
           backgroundColor: '#ffffff'
           editorBackgroundColor: '#f1f1f1'
           placeholderColor: '#6c757d'
         buttons:
           color: '#fca311'
         typingIndicator:
           color: '#fca311'
     plugins:
       - stackademy_sql

From `src/frontoffice/llm-clients/stackademy-sql.yaml <https://github.com/smarter-sh/stackademy/blob/main/src/frontoffice/llm-clients/stackademy-sql.yaml>`__ in the :doc:`Stackademy example project </smarter-framework/smarter-manifests/stackademy>`.



Technical Reference
-------------------

.. toctree::
   :maxdepth: 1

   llmclient/api
   llmclient/models
   llmclient/sam
   llmclient/serializers
   llmclient/react-ui
   llmclient/reports
   llmclient/helper
   llmclient/kubernetes-ingress
   llmclient/management-commands
   llmclient/middleware
   llmclient/tasks
   llmclient/signals
   llmclient/urls
   llmclient/utils
   llmclient/views


Sandbox Mode
------------

Smarter LLMClients can be operated in a 'Sandbox Mode', which restricts their
capabilities to ensure safe experimentation and testing. In this mode, llmclient
are only addressable using URL schemes that authenticate with Django sessions.
That is, they cannot be accessed via API keys nor will they function using
URL schemas such as `stackademy.1234-5678-9012.api.example.com`.

An example sandbox mode url:

  ``https://platform.smarter.sh/workbench/stackademy-sql/chat/``



Deploying
---------

Deploy a Smarter LLMClient using the Smarter CLI. For example:

.. code-block:: bash

  smarter deploy llmclient stackademy-sql

.. code-block:: bash

  smarter deploy llmclient -h
  Deploys a LLMClient:

  smarter deploy llmclient <name> [flags]

  The Smarter API will deploy the LLMClient.

  Usage:
    smarter deploy llmclient <name> [flags]

  Flags:
    -h, --help   help for llmclient

  Global Flags:
        --api_key string         Smarter API key to use
        --config string          config file (default is $HOME/.smarter/config.yaml)
        --environment string     environment to use: local, alpha, beta, next, prod. Default is prod
    -o, --output_format string   output format: json, yaml (default "json")
    -v, --verbose                verbose output

A deployed LLMClient answers at its url, which ``smarter describe llmclient <name>`` shows as
``status.url``. On a platform in AWS, Smarter creates the url's DNS record, its Kubernetes
ingress and its TLS certificate, which take a few minutes. On a platform that runs in Docker on
your own computer, the url is a localhost url, e.g.
``http://stackademy-sql.3141-5926-5359.api.localhost:9357/``, which every browser resolves to your
computer, so it works as soon as the LLMClient is deployed, without DNS. ``smarter undeploy
llmclient <name>`` takes it offline again.

A manifest's ``spec.config.prompt.deployed`` can deploy or undeploy an LLMClient too: ``true``
deploys it, and ``false`` undeploys it. Leave it out to keep the LLMClient as it is, so that
applying a deployed LLMClient's manifest again, e.g. to change its system prompt, doesn't take it
offline.


Updating
--------

Update a Smarter LLMClient using the Smarter CLI. For example:

.. code-block:: bash

  smarter apply -f path/to/llmclient-manifest.yaml

An LLMClient that is deployed stays deployed, unless the manifest says ``deployed: false``.


Deleting
--------

Delete a Smarter LLMClient using the Smarter CLI. For example:

.. code-block:: bash

  smarter delete llmclient stackademy-sql


Testing
-------

Test your Smarter LLMClient using the Smarter Workbench while in Sandbox Mode.

.. raw:: html

   <div style="text-align: center;">
     <video src="https://cdn.smarter.sh/videos/read-the-docs2.mp4"
            autoplay loop muted playsinline
            style="width: 100%; height: auto; display: block; margin: 0; border-radius: 0;">
       Sorry, your browser doesn't support embedded videos.
     </video>
     <div style="font-size: 0.95em; color: #666; margin-top: 0.5em;">
       <em>Smarter Prompt Engineering Workbench Demo</em>
     </div>
   </div>
   <br/>


Usage Reports
-------------

An LLMClient reports its usage over time: the prompts that it answered and the ones that failed, the LLM calls that
they took, with their tokens and cost, and who sent them, with which API key, from which account. Its report breaks
the calls down by model and Provider, and by source: the LLMClient's own calls, and each of its guardrails' checks.
It lists the tools that its prompts called (plugins, MCP Clients, Extensions), its requests by command, e.g.
``prompt`` or ``apply``, and its failed requests by HTTP status. Its history lists its requests one by one, newest
first, and the summary lists every LLMClient that the user may read, with when each was last used. See :doc:`/smarter-platform/system-administration/costs-and-auditing/usage-reports`.

Monitoring
----------

Use ad hoc Sql queries to monitor your Smarter LLMClient's production performance and usage.

See:

 - :py:class:`smarter.apps.frontoffice.llmclient.models.LLMClientRequests`
 - :py:class:`smarter.apps.backoffice.llmtool.models.PluginSelectorHistory`
 - :py:class:`smarter.apps.core.journal.models.SAMJournal`

Scaling
-------

If you use Kubernetes Smarter LLMClients will scale seamlessly with demand.
See `https://kubernetes.io/docs/tasks/run-application/horizontal-pod-autoscale/ <https://kubernetes.io/docs/tasks/run-application/horizontal-pod-autoscale/>`__ for more information.

Trouble Shooting
-----------------

Beyond the Django models listed above, you should also check the smarter pod logs
for any errors. Use the following command to view the logs:

.. code-block:: bash

  kubectl logs -n <namespace> <smarter-pod-name>

for example,

.. code-block:: bash

  kubectl logs -n smarter-platform-prod smarter-68f445c866-59lmp
