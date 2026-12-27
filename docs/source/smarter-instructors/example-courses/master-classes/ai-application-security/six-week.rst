AI Application Security Master Class: Six-Week Online Course
============================================================

A six-week online master class for experienced developers and engineers who are responsible for the
safety of an AI application. Over 18 hours, students follow one argument through every layer of a
production platform: every defense fails someday, so security depends on what an attacker can reach
next. They attack a local copy of Smarter, read the code that stopped them and the commits that
explain it, and apply each lesson to an AI application of their own. Each topic is a one-hour
module: a 30-minute recorded lecture, and a lab done in the week's live session. Week 1 covers the
threat and Python, week 2 secrets and Django, week 3 Celery, Redis and prompt injection, week 4 the
LLM's output, agency and tools, week 5 MCP, containers and the network, and week 6 AWS, the pipeline
and operations. See :doc:`/smarter-instructors/example-courses/micro-courses/course-formats` for the
grading scale and the course policies, and :doc:`../ai-application-security` for an overview of the
subject.

At a Glance
-----------

.. list-table::
   :widths: 25 75

   * - **Students**
     - Experienced developers, platform engineers and security engineers who build, run or review AI
       applications.
   * - **Format**
     - Each week, three 30-minute recorded lectures (1 hour 30) and one 90-minute live session for
       the week's three labs: 3 hours of instruction a week, 18 in all.
   * - **Deployment**
     - On each student's computer, working before the first live session: Smarter from source under
       Docker Compose, and the student's project. Module 15 adds a local ``kind`` cluster, for which
       students stop Smarter's containers.
   * - **Models**
     - One inexpensive OpenAI model, for the LLMClients in Modules 1, 9, 11 and 13. Attack tests use
       a fake LLM.
   * - **Workload**
     - 3 hours of instruction and 3 to 5 hours of assignments each week, and 15 to 20 hours for the
       capstone, in week 6 and the two weeks after.
   * - **Cost**
     - Free software, plus an OpenAI API key with a few dollars of credit: about $5 to $10 per
       student. Cap each student's spending with a :doc:`Budget
       </smarter-resources/smarter-budget>`.

Rules of Engagement
-------------------

.. include:: rules-of-engagement.txt

Learning Objectives
-------------------

By the end of the course, students can:

1. Model the threats to an AI application across all of its layers, and rank its components by blast radius.
2. Defend a Python project's supply chain, and recognize, exploit and fix the language's common attack targets.
3. Protect a Django application's edge, tenants and secrets, and design asynchronous work with Celery and Redis that
   stays correct and authorized when it runs late, twice or concurrently.
4. Measure guardrails against prompt injection, treat an LLM's output as untrusted, and limit what a fooled LLM can do.
5. Isolate tools and third-party code from the application's credentials, and control what they can reach.
6. Apply least privilege to containers, Kubernetes, AWS and the build pipeline, and verify what they run.
7. Prove that a control works with an automated attack, detect the attack in the logs, and report a vulnerability
   responsibly.

Technical Prerequisites
-----------------------

- **Required:** professional experience with Python, including packages, decorators and a test
  framework, and with a web framework. Django is the one that the course reads.
- **Required:** HTTP and REST APIs, SQL, Git and GitHub, and working in a terminal with common Linux
  commands.
- **Required:** Docker, at the level of writing a Dockerfile and a Compose file. Students new to it
  can take :doc:`/smarter-instructors/example-courses/micro-courses/docker` first.
- **Required by the first live session:** *the student's project*, an AI application of their own
  that calls an LLM and gives it at least one tool, in Git, with tests, that the student is allowed
  to attack and to change. Check an employer's policy before the course. A student without one can
  build a small one from the first exercises of
  :doc:`/smarter-instructors/example-courses/micro-courses/full-stack-development`.
- **Required by the first live session:** Docker Desktop or Docker Engine with Compose, at least 16
  GB of memory, Python 3.12 or later, and Smarter running from source as described in
  :doc:`/smarter-platform/installation/developer-installation`, without AWS or Kubernetes
  credentials. Ask for a screenshot of the running web console before the first live session.
- **Required before Module 14:** ``helm``, ``kubectl``, ``kind`` and ``cosign`` on the same
  computer.
- **Helpful:** Celery and Redis, the basics of Kubernetes, and reading Terraform. Students who want
  them first can take :doc:`/smarter-instructors/example-courses/micro-courses/kubernetes` and
  :doc:`/smarter-instructors/example-courses/micro-courses/infrastructure-as-code`.
- **Not needed:** experience in security, machine learning, or an AWS account.

Schedule
--------

Students watch the week's three lectures before its live session. Each module is described under
`The Modules`_.

.. list-table::
   :header-rows: 1
   :widths: 10 45 45

   * - Week
     - Lectures
     - Assignment
   * - 1
     - Modules 1 to 3: the attack surface; the pip supply chain; common Python attack targets.
     - Assignment 1: Threat Model and Python Audit.
   * - 2
     - Modules 4 to 6: secrets in a Python process; the request's edge; identity, tenancy and
       authorization.
     - Assignment 2: Secrets, the Edge and the Tenants.
   * - 3
     - Modules 7 to 9: the queue as a trust boundary; safe asynchronous code; prompt injection and
       guardrails.
     - Assignment 3: The Queue and Its Tasks.
   * - 4
     - Modules 10 to 12: untrusted output; excessive agency and cost; tools that reach out, and code
       you didn't write.
     - Assignment 4: Fool It, and Contain It.
   * - 5
     - Modules 13 to 15: MCP in both directions; containers and Kubernetes; network policy and
       egress.
     - Assignment 5: A Deployment with a Small Blast Radius. Capstone choice.
   * - 6
     - Modules 16 to 18: AWS with Terraform; the pipeline and the release; detect, respond and prove
       it.
     - Capstone, due two weeks after the last live session.

Live Sessions
~~~~~~~~~~~~~

This course's live sessions differ from the standard session in
:doc:`/smarter-instructors/example-courses/micro-courses/course-formats`, because they hold the
labs:

- **15 minutes:** questions on the week's lectures, and the most instructive attack test submitted
  since the last session.
- **75 minutes:** the week's three labs, 25 minutes each. The instructor demonstrates the attack
  that opens each lab, then students work in pairs in breakout rooms.

Students finish any lab that runs over on their own, before starting the week's assignment.
Assignments are due before the next live session.

The Modules
-----------

.. include:: modules.txt

The Modules in the Source Code
------------------------------

.. include:: source-code.txt

Grading
-------

.. list-table::
   :header-rows: 1
   :widths: 60 40

   * - Component
     - Weight
   * - Graded assignments
     - 50% (5 × 10%)
   * - Participation (labs and live sessions)
     - 10%
   * - Capstone project
     - 40%

The grading scale, the rubric levels and the course policies are those of
:doc:`/smarter-instructors/example-courses/micro-courses/course-formats`. The course has one policy
of its own: a student who breaks the rules of engagement fails the assignment or capstone in
question, however good the finding.

Graded Assignments
------------------

Each assignment builds on the week's labs, in the student's project, and is submitted as a pull
request against it, with the security dossier brought up to date.

Assignment 1: Threat Model and Python Audit
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Students finish the threat model, lock and audit the project's Python dependencies, and complete the
gallery of vulnerable functions.

**Turn in:** the pull request, with ``threat-model.md`` and the first tests in ``attacks/``.

.. list-table::
   :header-rows: 1
   :widths: 22 8 35 35

   * - Criterion
     - Pts
     - Exemplary
     - Developing
   * - Threat model
     - 7
     - Trust boundaries drawn from this application, ranked by blast radius.
     - A list of threats that would fit any application.
   * - Supply chain
     - 7
     - Hashed lockfile, every advisory sorted with a reason, new releases delayed.
     - Pins without hashes, or advisories ignored without a reason.
   * - Python targets
     - 6
     - Eight exploits kept as tests, each failing on the vulnerable version.
     - Fixes without the exploit that proves them.

Assignment 2: Secrets, the Edge and the Tenants
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Students finish the hunt for the planted key, protect the project's edge, and test who may read and
change what, for at least two tenants or users.

**Turn in:** the pull request, with the attack tests and the permission matrix.

.. list-table::
   :header-rows: 1
   :widths: 22 8 35 35

   * - Criterion
     - Pts
     - Exemplary
     - Developing
   * - Secrets
     - 7
     - The planted key hunted everywhere it could appear, with a test for each place.
     - Checked the log at INFO only.
   * - Edge
     - 6
     - Each refusal tested, and an honest user behind a shared address still served.
     - A rate limit that blocks a whole office.
   * - Tenancy
     - 7
     - A matrix of who may do what, tested, with a row that proves the test can fail.
     - Only the permitted cases tested.

Assignment 3: The Queue and Its Tasks
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Students defend the project's queue against a forged message, make its task safe to repeat, delay
and race, and decide what each control does when Redis is unavailable.

**Turn in:** the pull request, with the attack tests, and the dossier's rows for the queue.

.. list-table::
   :header-rows: 1
   :widths: 22 8 35 35

   * - Criterion
     - Pts
     - Exemplary
     - Developing
   * - The queue
     - 7
     - A forged task is refused, and each worker holds only what its tasks need.
     - A password on Redis and nothing else.
   * - Asynchronous patterns
     - 9
     - Repeated, late, unauthorized and racing tasks each tested, and safe.
     - Only the case where everything goes well.
   * - When Redis is away
     - 4
     - Each control fails open or closed by a decision, recorded with its reason.
     - Not considered.

Assignment 4: Fool It, and Contain It
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Students measure the project's guardrails with ten attacks and ten innocent messages, make its
output harmless, and move one tool out of reach of the application's credentials.

**Turn in:** the pull request, with the attack tests, the table of measurements, and a paragraph on
the attack that still works.

.. list-table::
   :header-rows: 1
   :widths: 22 8 35 35

   * - Criterion
     - Pts
     - Exemplary
     - Developing
   * - Injection measured
     - 5
     - Attacks and innocent messages both counted, before and after each guardrail.
     - "It blocked my attack."
   * - Agency and output
     - 5
     - No prompt can choose whose data a tool returns, and hostile output is harmless.
     - The system prompt asks the LLM to behave.
   * - Isolation
     - 7
     - The tool runs without the application's credentials, and a test that looks for them finds
       none.
     - A separate function in the same process.
   * - Honesty
     - 3
     - The attack that still works is described, and what limits it.
     - Claims that injection is solved.

Assignment 5: A Deployment with a Small Blast Radius
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Students harden the project's image and its workflows, write a network policy or an outbound
allowlist for it, and compare the identities of its parts with those in Smarter's ``rbac.yaml``. The
pipeline and AWS are the subjects of week 6's lectures, so this assignment is due at the start of
week 6's live session.

**Turn in:** the pull request, and a one-page ranking of Smarter's pods by blast radius, from
``iam-irsa.tf``.

.. list-table::
   :header-rows: 1
   :widths: 22 8 35 35

   * - Criterion
     - Pts
     - Exemplary
     - Developing
   * - Container
     - 6
     - Runs as a user that doesn't own its code, read-only, without capabilities.
     - Non-root, able to rewrite itself.
   * - Cluster and network
     - 6
     - One identity for each workload; default deny proved from inside a pod.
     - Policies written and never tested.
   * - Pipeline
     - 4
     - Actions pinned, token limited, untrusted text kept out of scripts.
     - Pinned by tag.
   * - Blast radius
     - 4
     - Smarter's pods ranked by what their roles allow, argued from the Terraform.
     - A summary of the documentation.

Capstone Projects
-----------------

Students choose one in week 5, work on it in week 6, and submit it two weeks after the last live
session. Presentations are in an extra session at the end of those two weeks.

.. include:: capstones.txt

Recommended Texts
-----------------

- **Pre-reading:** `How Smarter Protects MCP Servers
  <https://blog.smarter.sh/2026/12/16/smarter-mcp-server-security/>`__, whose argument is the
  course's, and Norm Hardy's *The Confused Deputy* (1988), before week 1.
- **Required:** Steve Wilson, *The Developer's Playbook for Large Language Model Security*
  (O'Reilly, 2024), before Module 9.
- **Reference:** Adam Shostack, *Threat Modeling: Designing for Security* (Wiley, 2014), for Module
  1 and the dossier.
- **Reference:** Dennis Byrne, *Full Stack Python Security* (Manning, 2021), for Modules 3 to 6.
- **Reference:** Heather Adkins and others, *Building Secure and Reliable Systems* (O'Reilly, 2020),
  `free online <https://sre.google/books/>`__, on least privilege, failing safely and recovery, for
  Modules 7, 8 and 18.
- **Reference:** Liz Rice, *Container Security*, 2nd edition (O'Reilly, 2025), and Andrew Martin and
  Michael Hausenblas, *Hacking Kubernetes* (O'Reilly, 2021), for Modules 14 and 15.
- **In the repository:** :doc:`/smarter-platform/system-administration/security/application`,
  :doc:`/smarter-platform/system-administration/security/infrastructure`,
  :doc:`/smarter-platform/system-administration/security/supply-chain`, and ADRs :doc:`016
  </adr/016-security>`, :doc:`030 </adr/030-task-queues>` and :doc:`038
  </adr/038-tool-isolation-and-egress>`.

Further Study
-------------

.. include:: further-study.txt
