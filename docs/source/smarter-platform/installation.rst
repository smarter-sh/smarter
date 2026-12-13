Installation
============

Most organizations that install Smarter already have AI applications, and want control of what those
applications spend, which AI vendors they use, and what data they send. They start by putting the
applications behind the :doc:`Smarter Proxy </smarter-resources/smarter-proxy>`, one at a time, with no
change to the applications beyond an address and a key. `Getting Started With Smarter Proxy Service
<https://blog.smarter.sh/2026/12/09/getting-started-smarter-proxy/>`__ describes that first month, for
managers as well as engineers. The Proxy is part of every installation below, and is on from the first login.

The first decision is who runs Smarter: a Smarter hosting partner, or you.

.. _smarter-hosting-options:

Hosting Options
---------------

There are five ways to run Smarter. All of them run the same open-source software, and in all of them you
build your own AI applications.

.. list-table::
   :header-rows: 1
   :widths: 28 34 38

   * - Option
     - Best for
     - Who does what
   * - **Hosted: a shared Smarter installation**
     - A proof of concept
     - The partner runs one installation for several organizations, whose accounts are kept apart. You sign in and
       start building. The partner controls the installation's settings and the timing of its updates.
   * - **Hosted: your own Smarter installation**
     - A team, several environments, production
     - The partner installs, updates, monitors and backs up an installation that only you use, in the
       partner's cloud account. You administer it.
   * - **Hosted: a managed account**
     - Strict data privacy rules, business continuity, a customized Smarter
     - The partner does the same work, in an AWS account that your organization owns and pays for. You can
       change partners without moving the installation.
   * - **Self-hosted: Docker on one computer or server**
     - A hands-on trial by a technical team
     - You do everything. It doesn't scale automatically, and there is no spare if the server fails.
   * - **Self-hosted: your own Kubernetes**
     - Production, in an organization with a Kubernetes support team
     - You do everything, with complete control, in your own cloud account or data center.

`Smarter Hosting Options <https://blog.smarter.sh/2026/12/12/smarter-hosting-options/>`__ compares the five in
full: who is responsible for what, what each one costs, and what to ask about data privacy.

Hosted by a Smarter Partner
---------------------------

Unless your organization has engineers who already run Kubernetes in production, we recommend a Smarter
Certified Hosting Partner. Partners are vetted for the skills that the platform needs, and customarily work
under a service-level agreement (SLA). For most proofs of concept, start on a shared installation, with sample or
public data, and move to an installation of your own when a team joins or the project heads to production. Your
manifests work unchanged on any of them.

`Find a Smarter hosting partner <https://smarter.sh/partners>`__, and tell them what you want to build, who will use
it and what data it needs.

Self-Hosted
-----------

1. **Docker: the Quick Start**

   The quickest way to run Smarter yourself. Docker Compose runs every component of the platform in
   containers, on your own computer or on one virtual server. It is meant for evaluating the platform, for a
   pilot, and for personal use. Follow the :doc:`Quick Start Guide <installation/quick-start>`.

2. **Kubernetes: production**

   Smarter runs in production on Kubernetes, where it scales automatically with demand: on AWS, where the project's
   Terraform scripts build the infrastructure for you, or on any other cluster, including one in your own data
   center. Follow the :doc:`Production Deployment guide <installation/production-deployment>`.

   .. note::

      Hosting Smarter in production is complex and skills intensive. A production
      deployment involves a Kubernetes cluster, a database server, extensive knowledge
      of networking and Internet security, a broad range of cloud services, backups, regular
      upgrades, and someone who keeps all of it running. Plan on about half of a qualified engineer's
      time. The largest cost of self-hosting is usually your own people, not the cloud bill.

Developing Smarter Itself
-------------------------

To contribute to the project, or to change Smarter's code for your own use, build and run it from source,
with Docker Compose. Follow the :doc:`Developer Installation Guide <installation/developer-installation>`.
