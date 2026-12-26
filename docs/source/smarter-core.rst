Core
====

Everything that happens on a Smarter platform begins with the same few questions. Who is asking? Which account do they
belong to, and what may they do in it? What will it cost, and who pays? Which credential does the work need, and what
record will there be that it happened? The core apps answer those questions once, for the whole platform.

.. image:: /_static/landing/core.svg
   :alt: An LLMClient, a Guardrail, a Proxy and any new kind of resource all stand on the core, which answers five
         questions for each of them: who is asking (User, SmarterAuthToken), what may they do (Account), what may it
         spend (Budget), which credential does it need (Secret), and what record is left (Journal).
   :width: 100%
   :class: img-bottom-margin

They are the low-level foundation: users and accounts, sign-in and permissions, API keys and Secrets, budgets, the audit
journal, and the services that reach the cloud. Their concern is identity, ownership and trust, whatever the resource. An
LLMClient, a Guardrail and a Proxy are very different things, but each of them has an owner, is applied from a manifest and
leaves an entry in the journal. Because those rules live beneath all three, they hold for all three, and for whatever kind
of resource is added next.

The :doc:`back office </smarter-backoffice>` and the :doc:`front office </smarter-frontoffice>` are built on the core. When a
core app needs something from above, for example to find every resource that a user owns before that user is deleted, the
higher app registers a function for it with :doc:`the platform app </smarter-framework/developer-reference/smarter-platform>`.

In the source, the group is `smarter/apps/core <https://github.com/smarter-sh/smarter/tree/main/smarter/smarter/apps/core>`__.

What the Core Decides
---------------------

**Who you are, and what you may do.** The :doc:`account app </smarter-resources/smarter-account>` holds users, the accounts
they belong to, their roles and their sessions. Every resource has an owner, and ownership decides who can read, use and
change it. :doc:`User roles </smarter-platform/system-administration/accounts-and-access/user-management>` and
:doc:`accounts </smarter-platform/system-administration/accounts-and-access/account-management>` explain the rules to an
administrator.

**How a program proves it.** The drf app issues :doc:`API keys </smarter-resources/smarter-authtoken>` and checks them on
each request to the :doc:`Smarter API </smarter-framework/smarter-api>`. :doc:`Secrets </smarter-resources/smarter-secret>`
keep the credentials that the platform itself uses, such as a provider's API key, encrypted.

**What it may spend.** A :doc:`Budget </smarter-resources/smarter-budget>` limits an account, a user or a single resource, and
Smarter refuses the request that would exceed it.

**How a resource is declared.** The manifest app is the engine behind every
:doc:`manifest </smarter-framework/smarter-manifests>`. It validates the YAML, and its
:doc:`broker model </smarter-framework/smarter-broker-model>` turns each verb of the CLI into work on the database.
:doc:`Annotations </smarter-framework/developer-reference/smarter-annotation>` let an organization tie any resource to its own
systems.

**What it leaves behind.** The :doc:`journal </smarter-framework/developer-reference/smarter-journal>` records the platform's
operations, so that a question can still be answered months later.

**How Smarter reaches the outside world.** DNS records, TLS certificates, Kubernetes and email all go through the
:doc:`infrastructure app </smarter-framework/technologies/infrastructure>`, which keeps any one cloud provider's details out of
the rest of the code.

The Core Apps
-------------

.. toctree::
   :maxdepth: 1

   Account <smarter-resources/smarter-account>
   Annotation <smarter-framework/developer-reference/smarter-annotation>
   Custom Domain <smarter-resources/smarter-custom-domain>
   Docs <smarter-core/docs>
   DRF <smarter-framework/developer-reference/smarter-drf>
   DRF: Authtoken <smarter-resources/smarter-authtoken>
   Identity <smarter-resources/account/sam>
   Identity: Budget <smarter-resources/smarter-budget>
   Infrastructure <smarter-framework/technologies/infrastructure>
   Journal <smarter-framework/developer-reference/smarter-journal>
   Manifest <smarter-framework/smarter-broker-model>
   Platform <smarter-framework/developer-reference/smarter-platform>
   Secret <smarter-resources/smarter-secret>
