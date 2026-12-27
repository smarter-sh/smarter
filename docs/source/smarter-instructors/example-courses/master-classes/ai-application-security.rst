AI Application Security Master Class
====================================

**Why Smarter.** An LLM reads its instructions and its data as one stream of text, so a sentence hidden in a web
page can steer it as surely as a request from the person it works for. Filters catch many of these attacks, and
sooner or later somebody writes one that gets through. An AI application is therefore only as safe as what happens
next: which tools a fooled LLM can call, which credentials those tools hold, which hosts they can reach, and who
finds out. Those questions have their answers in every layer that the application runs on, from a Python package to
a Celery queue, a Kubernetes Role and a firewall rule.

Few courses can show all of those layers in one working system. Smarter can, because it is a production platform for
AI applications whose application code, `Helm chart
<https://github.com/smarter-sh/smarter/tree/main/helm/charts/smarter>`__ and `AWS infrastructure
<https://github.com/smarter-sh/smarter-infrastructure>`__ are all public. It runs LLM-chosen
`tool calls <https://github.com/smarter-sh/smarter/tree/main/smarter/smarter/apps/backoffice/llmtool/runner>`__ in a worker that holds none of the platform's credentials. It screens prompts,
tool results and answers with `guardrails <https://github.com/smarter-sh/smarter/tree/main/smarter/smarter/apps/backoffice/guardrail>`__, and assumes that they will miss something. One
`hardened function <https://github.com/smarter-sh/smarter/blob/main/smarter/smarter/apps/backoffice/llmtool/plugin/safe_http.py>`__ makes the requests to addresses that an LLM or a manifest's
author chose. Its `network policies <https://github.com/smarter-sh/smarter-infrastructure/blob/main/aws/terraform/smarter/network_policy.tf>`__ deny everything that they don't
name. The commits are as useful as the code, since they record the controls that looked right and weren't: files made
read-only and owned by the process that they were meant to stop, a sandbox that ran hostile code safely after the
application had already imported it, and a hardening of Redis that became an outage.

**What the course covers.** Eighteen one-hour modules, each a 30-minute lecture and a 30-minute lab, in eight
themes. One argument runs through them: every defense fails someday, so security depends on what an attacker can
reach next.

- **The threat.** The attack surface of an AI application, its trust boundaries, and blast radius.
- **Python.** The pip supply chain, from typosquatting to a release that is malicious for three days; the common
  Python attack targets, such as ``eval()``, ``pickle``, YAML, archives, subprocesses and ``import`` itself; and
  secrets in a running process.
- **Django.** The request's edge, from host checks to rate limits; and identity, tenancy and authorization.
- **Distributed systems.** Celery and Redis as a trust boundary, with the attacks on queues, workers, schedulers and
  shared caches; and the coding patterns that keep asynchronous work safe when it runs late, twice or at the same
  time as something else.
- **The LLM.** Prompt injection and guardrails; model output as untrusted input; and excessive agency and runaway
  cost.
- **Tools.** Server-side request forgery, and code that you didn't write; and the Model Context Protocol, as a client
  and as a server.
- **Containers and the cluster.** Docker and Kubernetes, with an identity for every kind of pod; and network policy and
  egress control.
- **The cloud, the pipeline and operations.** AWS with Terraform; the build pipeline and signed releases; and
  detection, response, and proof that a control still works.

**Look at.**

- `ADR 016 <https://github.com/smarter-sh/smarter/blob/main/docs/source/adr/016-security.rst>`__, the platform's security rules, with an inventory of its controls and
  their gaps.
- `apps/backoffice/llmtool/runner/ <https://github.com/smarter-sh/smarter/tree/main/smarter/smarter/apps/backoffice/llmtool/runner>`__ and `apps/backoffice/llmtool/plugin/safe_http.py <https://github.com/smarter-sh/smarter/blob/main/smarter/smarter/apps/backoffice/llmtool/plugin/safe_http.py>`__, where tool calls are isolated and their requests
  checked.
- `lib/django/middleware/ <https://github.com/smarter-sh/smarter/tree/main/smarter/smarter/lib/django/middleware>`__ and `lib/celery_conf/ <https://github.com/smarter-sh/smarter/tree/main/smarter/smarter/lib/celery_conf>`__, the edge of the web server and of the workers.
- `helm/charts/smarter/templates/rbac.yaml <https://github.com/smarter-sh/smarter/blob/main/helm/charts/smarter/templates/rbac.yaml>`__ and `smarter-infrastructure: aws/terraform/smarter/iam-irsa.tf <https://github.com/smarter-sh/smarter-infrastructure/blob/main/aws/terraform/smarter/iam-irsa.tf>`__, what each kind of pod
  may do in the cluster and in AWS.

Each course plan lists every file and commit that it uses, module by module, under *The Modules in the Source Code*.

**Read.** :doc:`/smarter-platform/system-administration/security`, :doc:`/smarter-resources/smarter-guardrail`,
:doc:`/smarter-resources/smarter-secret`, :doc:`ADR 016 </adr/016-security>`, :doc:`ADR 030 </adr/030-task-queues>`,
:doc:`ADR 038 </adr/038-tool-isolation-and-egress>`, `How Smarter Protects MCP Servers
<https://blog.smarter.sh/2026/12/16/smarter-mcp-server-security/>`__, and `LLM Tool Calls: A Vibrant and Dynamic
Attack Surface for Bad Actors <https://blog.smarter.sh/2026/11/26/llm-tool-call-security/>`__.

**Exercises.**

- Build a harmless package that runs code when it is installed, then install it in a way that can't.
- Exploit eight vulnerable Python functions, fix each one, and keep the exploits as tests.
- Forge a Celery task, watch a worker obey it, and take away the worker's reason to.
- Get a fake secret out of an LLMClient that is told to keep it, then measure how much each guardrail helps, and how
  many innocent messages it blocks.
- Move a tool into a process that has nothing worth stealing, and prove it with a test that tries.
- Rank a platform's pods by what a thief could do with each one's credentials, from its Terraform alone.
- Attack a partner's AI application, by agreement, and answer the report on your own.

**Course plans.** Two complete, ready-to-teach plans of 18 hours each, with a schedule, graded assignments and rubrics,
two capstone projects, recommended texts, further study and technical prerequisites. Each opens with rules of
engagement, because students attack software throughout, always their own and always on their own computers. The
grading scale and the course policies are those of
:doc:`/smarter-instructors/example-courses/micro-courses/course-formats`. Students new to security can start with
:doc:`/smarter-instructors/example-courses/micro-courses/secure-software`, and those who want to build an AI application
before they defend one can take
:doc:`/smarter-instructors/example-courses/master-classes/ai-application-development`.

.. toctree::
   :maxdepth: 1

   Three-day classroom course: 18 hours <ai-application-security/three-day>
   Six-week online course: 18 hours <ai-application-security/six-week>

See the :doc:`Smarter Instructor Guide </smarter-instructor>` to install Smarter and set up
a class.
