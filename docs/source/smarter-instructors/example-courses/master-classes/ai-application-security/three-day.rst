AI Application Security Master Class: Three-Day Classroom Course
================================================================

A three-day classroom master class for experienced developers and engineers who are responsible for
the safety of an AI application. Over 18 hours, students follow one argument through every layer of
a production platform: every defense fails someday, so security depends on what an attacker can
reach next. They attack a local copy of Smarter, read the code that stopped them and the commits
that explain it, and apply each lesson to an AI application of their own. Each topic is a one-hour
module, a 30-minute lecture and a 30-minute lab. Day 1 covers the threat, Python and Django; day 2
covers Celery and Redis, the LLM and its tools; and day 3 covers containers, the cluster, AWS, the
pipeline and operations. See
:doc:`/smarter-instructors/example-courses/micro-courses/course-formats` for the grading scale and
the course policies, and :doc:`../ai-application-security` for an overview of the subject.

At a Glance
-----------

.. list-table::
   :widths: 25 75

   * - **Students**
     - Experienced developers, platform engineers and security engineers who build, run or review AI
       applications.
   * - **Format**
     - Three days of six hours of instruction, each day six one-hour modules. Breaks and lunch are
       not counted.
   * - **Deployment**
     - On each student's laptop, working before day 1: Smarter from source under Docker Compose, and
       the student's project. Module 15 adds a local ``kind`` cluster, for which students stop
       Smarter's containers.
   * - **Models**
     - One inexpensive OpenAI model, for the LLMClients in Modules 1, 9, 11 and 13. Attack tests use
       a fake LLM.
   * - **Workload**
     - About 2 hours each evening for the day's assignment, and 15 to 20 hours for the capstone in
       the two weeks after the course.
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
- **Required before day 1:** *the student's project*, an AI application of their own that calls an
  LLM and gives it at least one tool, in Git, with tests, that the student is allowed to attack and
  to change. Check an employer's policy before the course. A student without one can build a small
  one from the first exercises of
  :doc:`/smarter-instructors/example-courses/micro-courses/full-stack-development`.
- **Required before day 1:** Docker Desktop or Docker Engine with Compose, at least 16 GB of memory,
  Python 3.12 or later, and Smarter running from source as described in
  :doc:`/smarter-platform/installation/developer-installation`, without AWS or Kubernetes
  credentials. Send students the instructions at least a week ahead, and ask for a screenshot of the
  running web console.
- **Required before Module 14:** ``helm``, ``kubectl``, ``kind`` and ``cosign`` on the same
  computer.
- **Helpful:** Celery and Redis, the basics of Kubernetes, and reading Terraform. Students who want
  them first can take :doc:`/smarter-instructors/example-courses/micro-courses/kubernetes` and
  :doc:`/smarter-instructors/example-courses/micro-courses/infrastructure-as-code`.
- **Not needed:** experience in security, machine learning, or an AWS account.

Schedule
--------

Each module is described under `The Modules`_.

.. list-table::
   :header-rows: 1
   :widths: 10 30 30 30

   * - Day
     - Morning (3 hours)
     - Afternoon (3 hours)
     - Evening
   * - 1
     - Modules 1 to 3: the attack surface; the pip supply chain; common Python attack targets.
     - Modules 4 to 6: secrets in a Python process; the request's edge; identity, tenancy and
       authorization.
     - Assignment 1, due at the start of day 2.
   * - 2
     - Modules 7 to 9: the queue as a trust boundary; safe asynchronous code; prompt injection and
       guardrails.
     - Modules 10 to 12: untrusted output; excessive agency and cost; tools that reach out, and code
       you didn't write.
     - Assignment 2, due at the start of day 3.
   * - 3
     - Modules 13 to 15: MCP in both directions; containers and Kubernetes; network policy and
       egress.
     - Modules 16 to 18: AWS with Terraform; the pipeline and the release; detect, respond and prove
       it.
     - Assignment 3, due two days after the course. Capstone choice.

Each day opens with 10 minutes of questions on the previous evening's assignment, taken from the
first lecture's time. The capstone is due two weeks after the course, because students need time to
attack each other's projects and to answer the reports.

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
     - 45% (3 × 15%)
   * - Participation (labs and questions)
     - 10%
   * - Capstone project
     - 45%

The grading scale, the rubric levels and the course policies are those of
:doc:`/smarter-instructors/example-courses/micro-courses/course-formats`. The course has one policy
of its own: a student who breaks the rules of engagement fails the assignment or capstone in
question, however good the finding.

Graded Assignments
------------------

Each assignment builds on the day's labs, in the student's project, and is submitted as a pull
request against it, with the security dossier brought up to date.

Assignment 1: Threat Model and Python Audit
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Students finish the threat model, lock and audit the project's Python dependencies, and complete the
gallery of vulnerable functions and the hunt for the planted key.

**Turn in:** the pull request, with ``threat-model.md`` and the first tests in ``attacks/``.

.. list-table::
   :header-rows: 1
   :widths: 22 8 35 35

   * - Criterion
     - Pts
     - Exemplary
     - Developing
   * - Threat model
     - 5
     - Trust boundaries drawn from this application, ranked by blast radius.
     - A list of threats that would fit any application.
   * - Supply chain
     - 5
     - Hashed lockfile, every advisory sorted with a reason, new releases delayed.
     - Pins without hashes, or advisories ignored without a reason.
   * - Python targets
     - 5
     - Eight exploits kept as tests, each failing on the vulnerable version.
     - Fixes without the exploit that proves them.
   * - Secrets
     - 5
     - The planted key hunted everywhere it could appear, with a test for each place.
     - Checked the log at INFO only.

Assignment 2: Fool It, and Contain It
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Students make the project's asynchronous task safe, measure its guardrails with ten attacks and ten
innocent messages, and move one tool out of reach of the application's credentials.

**Turn in:** the pull request, with the attack tests, the table of measurements, and a paragraph on
the attack that still works.

.. list-table::
   :header-rows: 1
   :widths: 22 8 35 35

   * - Criterion
     - Pts
     - Exemplary
     - Developing
   * - The queue and its tasks
     - 5
     - A forged task is refused; repeated, late and racing tasks are each tested and safe.
     - Only the case where everything goes well.
   * - Injection measured
     - 5
     - Attacks and innocent messages both counted, before and after each guardrail.
     - "It blocked my attack."
   * - Agency and output
     - 5
     - No prompt can choose whose data a tool returns, and hostile output is harmless.
     - The system prompt asks the LLM to behave.
   * - Isolation
     - 5
     - The tool runs without the application's credentials, and a test that looks for them finds
       none.
     - A separate function in the same process.

Assignment 3: A Deployment with a Small Blast Radius
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Students harden the project's image and its workflows, write a network policy or an outbound
allowlist for it, and rank Smarter's pods by blast radius from ``iam-irsa.tf`` and ``rbac.yaml``.

**Turn in:** the pull request, and the ranking, in one page.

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

Students choose one at the end of day 3, and submit it two weeks after the course. Presentations are
by video call.

.. include:: capstones.txt

Recommended Texts
-----------------

- **Pre-reading:** `How Smarter Protects MCP Servers
  <https://blog.smarter.sh/2026/12/16/smarter-mcp-server-security/>`__, whose argument is the
  course's, and Norm Hardy's *The Confused Deputy* (1988), before day 1.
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
