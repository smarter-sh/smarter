Back Office
===========

A person who asks a chatbot when their order will arrive sees one short answer. Behind it, a model had to be chosen and
paid for, the question screened, a database queried, the reply checked, and the whole exchange recorded. The back office
is where that work happens.

.. image:: /_static/landing/back-office.svg
   :alt: A person asks when their order will arrive, and reads: tomorrow, by noon. Between the two, the back office
         screens the question (Guardrail), asks a model (Provider, LLMHost), looks up the facts (SqlPlugin,
         Vectorsearch), checks the reply (Guardrail) and records the exchange (Prompt). Each part is set up once, and
         used in every application.
   :width: 100%
   :class: img-bottom-margin

Its apps are the machinery of an AI application: the models that it can use, the tools and data that it can reach, the
rules that govern it, and the prompts that pass through it. Few of the people who chat with an application will ever know
that these parts exist. Those who build and run it work with them every day, since most of an application's quality and
nearly all of its safety are settled here.

Each part is a resource of its own, and that is what makes the machinery manageable. A
:doc:`Guardrail </smarter-resources/smarter-guardrail>` that a compliance officer approved can protect twenty applications. A
:doc:`Connection </smarter-resources/smarter-connection>` to the sales database is set up once, by somebody who knows the
database, and used by people who don't. Change the :doc:`Provider </smarter-resources/smarter-provider>`, and the rest of
the application stays as it was.

The back office stands on the :doc:`core </smarter-core>`, which decides who may use each part and what it may spend. The
applications that bring the parts together are in the :doc:`front office </smarter-frontoffice>`.

In the source, the group is `smarter/apps/backoffice <https://github.com/smarter-sh/smarter/tree/main/smarter/smarter/apps/backoffice>`__.

What the Back Office Provides
-----------------------------

**Models.** A :doc:`Provider </smarter-resources/smarter-provider>` is a company's API, such as OpenAI's or Anthropic's, and an
:doc:`LLMHost </smarter-resources/smarter-llmhost>` is a model that you run yourself. The
:doc:`Proxy </smarter-resources/smarter-proxy>` puts software that already calls a provider under the same budgets and
guardrails, without rewriting it.

**Tools.** A model by itself can only write text. The :doc:`llmtool app </smarter-resources/smarter-llmtool>` lets it act:
query a database, call an API, search the web, show a file. It is the largest part of the back office, with seven kinds of
plugin of its own and the Extensions, and it is the way in for every other kind that a model can call. An
:doc:`MCPClient </smarter-resources/smarter-mcpclient>`, for example, borrows the tools of any MCP server. Smarter's own
:doc:`MCPServer </smarter-platform/system-administration/tools/mcpserver>` offers tools to AI agents.

**Data.** A :doc:`Vectorstore </smarter-resources/smarter-vectorstore>` holds your documents, and a
:doc:`Vectorsearch </smarter-resources/smarter-vectorsearch>` finds the right passage in them. A
:doc:`Connection </smarter-resources/smarter-connection>` reaches a database or an API that you already have. A
:doc:`Database </smarter-resources/smarter-database>` or a :doc:`FileStore </smarter-resources/smarter-file-store>` gives an
application somewhere to keep data of its own.

**Rules.** :doc:`Guardrails </smarter-resources/smarter-guardrail>` inspect what goes to the model and what comes back.

**The conversation.** The :doc:`harness </smarter-resources/smarter-harness>` runs each prompt, from the person's message to
the answer, and the :doc:`prompt app </smarter-resources/smarter-prompt>` keeps its history. An
:doc:`Orchestrator </smarter-resources/smarter-orchestrator>` divides a larger objective among several LLMClients. The
:doc:`visitor app </smarter-resources/llmclient/visitor/visitor>` remembers, with their consent, what the people who chat
prefer.

**The controls.** The :doc:`API </smarter-framework/smarter-api>` and the backend of the
:doc:`web console </smarter-framework/developer-reference/smarter-console>` are here too. They are how people and programs
operate everything above.

The Back-Office Apps
--------------------

.. toctree::
   :maxdepth: 1

   API <smarter-framework/smarter-api/code>
   Connection <smarter-resources/smarter-connection>
   Console <smarter-framework/developer-reference/smarter-console>
   Guardrail <smarter-resources/smarter-guardrail>
   Harness <smarter-resources/smarter-harness>
   LLMHost <smarter-resources/smarter-llmhost>
   LLMTool <smarter-resources/smarter-llmtool>
   MCPClient <smarter-resources/smarter-mcpclient>
   MCPServer <smarter-platform/system-administration/tools/mcpserver>
   Orchestrator <smarter-resources/smarter-orchestrator>
   Prompt <smarter-resources/smarter-prompt>
   Provider <smarter-resources/smarter-provider>
   Proxy <smarter-resources/smarter-proxy>
   Storage: Database <smarter-resources/smarter-database>
   Storage: FileStore <smarter-resources/smarter-file-store>
   Vectorsearch <smarter-resources/smarter-vectorsearch>
   Vectorstore <smarter-resources/smarter-vectorstore>
   Visitor <smarter-resources/llmclient/visitor/visitor>
