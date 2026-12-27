Building AI Applications
========================

**Why Smarter.** An AI application is more than a model: it is a model plus instructions, knowledge,
tools, guardrails and, increasingly, other models. Most courses can show these parts only one at a
time, in a different framework each, and only to students who can program. In Smarter, each part is
a resource declared in a short YAML manifest, with the same ``apply``, ``describe`` and ``delete``
lifecycle: :doc:`Vectorstores </smarter-resources/smarter-vectorstore>` on Qdrant or Pinecone for
retrieval, :doc:`SQL </smarter-resources/llmtool/plugin/sql>` and :doc:`API
</smarter-resources/llmtool/plugin/api>` plugins over a :doc:`Connection
</smarter-resources/smarter-connection>` for structured data, :doc:`MCP clients
</smarter-resources/smarter-mcpclient>` for the tools of any MCP server, :doc:`Guardrails
</smarter-resources/smarter-guardrail>` for safety, :doc:`Interviews
</smarter-resources/smarter-interview>` for conversations that must follow rules, a :doc:`Database
</smarter-resources/smarter-database>` for what the application itself has to remember, and an
:doc:`Orchestrator </smarter-resources/smarter-orchestrator>` for multi-agent workflows. A course
can cover the whole landscape of AI application architecture in a term, without first teaching a
programming language.

Students learn from complete, working applications, not diagrams. Every installation ships with
`twenty-six built-in LLMClients
<https://github.com/smarter-sh/example-manifests/tree/main/smarter/llm-clients>`__ to take apart,
such as `research_analyst
<https://github.com/smarter-sh/example-manifests/blob/main/smarter/llm-clients/llmclient-research-analyst.yaml>`__,
which searches the web through the Exa MCP server, reads pages and PDFs, and checks its citations
with an output guardrail; `twenty-eight ready-made MCP clients
<https://github.com/smarter-sh/example-manifests/tree/main/smarter/mcp-clients>`__ for services such
as GitHub, Notion, Linear and Stripe; twenty-one `sample plugins
<https://github.com/smarter-sh/example-manifests/tree/main/smarter/plugins>`__; and `Stackademy
<https://github.com/smarter-sh/stackademy>`__, a fictional online code academy whose course catalog
is served both from a database and from a REST API, and whose manifests are a git repository of
their own. One of its LLMClients, `stackademy_enrollment
<https://github.com/smarter-sh/stackademy/blob/main/src/frontoffice/llm-clients/stackademy-enrollment.yaml>`__,
enrolls students: it fills a cart from the course catalog, checks a promo code, adds the sales tax
and returns a confirmation number.

Smarter also makes the design decisions behind safe AI applications visible, where students can
see them and argue about them:

- A tool is used only after two decisions: Smarter
  :doc:`selects a plugin </smarter-resources/llmtool/nlp>` when the prompt matches its search
  terms, and only then does the model decide whether to call it.
- A SQL Plugin runs a fixed, `parameterized query
  <https://github.com/smarter-sh/stackademy/blob/main/src/frontoffice/plugins/sql/stackademy-sql.yaml>`__
  that the model can only fill in, so the model never writes SQL that runs. The ``data_analyst``
  LLMClient shows the other pattern: a skill that teaches the model a schema, so that it writes SQL
  for a person to review.
- An order, a quiz or a booking divides the work between the model and Smarter. The model
  understands what the person says; the :doc:`Interview </smarter-resources/smarter-interview>`
  chooses each step, and the :doc:`Catalog </smarter-resources/smarter-catalog>` prices the cart, so
  a student can't talk the model into a discount.
- An application that must remember something gets a :doc:`Database
  </smarter-resources/smarter-database>` of its own, with a size limit and an end date. The login
  that its plugins use can change rows and never a table.
- Credentials are :doc:`Secrets </smarter-resources/smarter-secret>`, named in a manifest but
  never shown to the model, and MCP connections are `restricted
  <https://github.com/smarter-sh/smarter/blob/main/smarter/smarter/apps/backoffice/mcpclient/connection.py>`__
  to public https endpoints, with an allow-list of the tools the model may use.
- An Orchestrator coordinates several LLMClients with one of five `strategies
  <https://github.com/smarter-sh/smarter/blob/main/smarter/smarter/apps/backoffice/orchestrator/enum.py>`__:
  sequential, parallel, supervisor, router and semantic router.
- Every request is :doc:`charged </smarter-platform/system-administration/costs-and-auditing/cost-accounting>` with its tokens, so students
  can compare one assistant with a workflow of several by cost and latency, as well as quality.

**What the course covers.** The anatomy of an AI application, and how each part appears as a
Smarter resource; models and prompts for applications, including structured output; retrieval:
embeddings, chunking, top-k, citations and measuring retrieval quality; structured data, and the
safe patterns for letting a model answer from a database; the application's own data, with its
limits and its end date; tools, function calling, plugin selection and installed Extensions; the
Model Context Protocol, and trusting an MCP server; tool safety and prompt injection through
retrieved content; structured conversations, such as orders, bookings and quizzes, in which rules
rather than the model decide what happens next; orchestration, from workflows to agents; evaluation
with test sets, rubrics and LLM judges; and the production concerns of guardrails, budgets, cost
accounting, the journal and deployment.

**Look at.**

- `example-manifests/llm-clients/
  <https://github.com/smarter-sh/example-manifests/tree/main/smarter/llm-clients>`__,
  especially ``customer_support``, ``research_analyst`` and ``data_analyst``. ``coffee_bar`` and
  ``help_desk`` hold Interviews.
- `example-manifests/mcp-clients/
  <https://github.com/smarter-sh/example-manifests/tree/main/smarter/mcp-clients>`__
  and `example-manifests/plugins/
  <https://github.com/smarter-sh/example-manifests/tree/main/smarter/plugins>`__.
- `example-manifests/vectorstores/
  <https://github.com/smarter-sh/example-manifests/tree/main/smarter/vectorstores>`__,
  one manifest for each kind of vector database.

Each course plan lists every manifest and file that it uses under *Smarter in the Source Code*.

**Read.** :doc:`/smarter-resources/smarter-vectorstore`,
:doc:`/smarter-resources/smarter-vectorsearch`, :doc:`/smarter-resources/smarter-mcpclient`,
:doc:`/smarter-resources/smarter-connection`, :doc:`/smarter-resources/llmtool/plugin/sql`,
:doc:`/smarter-resources/smarter-orchestrator`, :doc:`/smarter-resources/smarter-interview`,
:doc:`/smarter-resources/smarter-catalog`, :doc:`/smarter-resources/smarter-database`,
:doc:`/smarter-resources/llmtool/nlp`, `Getting Started with Smarter's CLI
<https://blog.smarter.sh/2026/02/07/getting-started-smarter-cli/>`__, `Introducing the Smarter MCP
Server <https://blog.smarter.sh/2026/10/30/what-is-an-mcp-server/>`__, `Smarter's MCP Server Gives
Sysadmins Live Platform Diagnostics in a Chat
<https://blog.smarter.sh/2026/11/03/smarter-operations-mcp-server/>`__, `Your First AI Application
With Smarter <https://blog.smarter.sh/2026/11/23/first-ai-application-part-1-workbench/>`__.

**Exercises.**

- Take the ``research_analyst`` manifest apart: list every resource it uses, what each does, and
  draw how a question flows through it. Confirm each step in the workbench's Console.
- Load a course syllabus and handbook into a Vectorstore, and build a teaching assistant that
  answers questions about them, with citations.
- Answer business questions in plain English over the Stackademy database, with the
  ``stackademy_sql`` SQL Plugin, and compare it with the ``data_analyst`` LLMClient, which writes
  SQL for a person to review. Which would you let a manager rely on, and why?
- Enroll in two courses with ``stackademy_enrollment``, changing your mind along the way, and try to
  argue the price down. Then list which decisions the model made, and which Smarter made.
- Build the same workflow as a single LLMClient and as an Orchestrator of several, and compare
  cost, latency and quality.

**Course plans.** Three complete, ready-to-teach plans, each with a schedule, graded assignments
and rubrics, two capstone projects, recommended texts, further study and technical prerequisites.
See :doc:`course-formats` for what the formats have in common.

.. toctree::
   :maxdepth: 1

   Classroom bootcamp: 8 hours <ai-applications/bootcamp>
   Two-week online course: 6 hours <ai-applications/two-week>
   Four-week online course: 12 hours <ai-applications/four-week>

See the :doc:`Smarter Instructor Guide </smarter-instructor>` to install Smarter and set up
a class.
