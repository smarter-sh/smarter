Security
========

Smarter applies one principle at every level of its stack: each part gets only the access, capabilities
and credentials that its work needs, and nothing more.

.. image:: ../../_static/security/least-privilege.svg
   :alt: Every level of the stack limits each part to what its work needs: the network, with security groups and
         Calico's policies between pods; the cloud, with an IAM role per workload; Kubernetes, with a
         ServiceAccount and a Role per kind of pod; and the application, with accounts, permissions, api keys and
         guardrails. smarter-infrastructure builds the network and the cloud with Terraform on AWS; Smarter and its
         Helm chart configure the rest. The platform's work is divided among kinds of pod that each do one job:
         the app, the operational worker, the infrastructure worker, which alone changes the cluster and DNS,
         Celery Beat, the Jobs, and the tool and Extension workers, which hold no credentials.

These pages describe each level as it is configured when you install as
:doc:`../installation/production-deployment` describes, the risk that Smarter's dependencies carry, and what
Smarter leaves to you.

Who hosts the platform decides where Smarter stores your data, and who controls the cloud account that it is in. It
doesn't decide where prompts go: they are sent to the AI vendor that you choose, unless you
:doc:`run the model yourself </smarter-resources/smarter-llmhost>`. The data privacy section of
`Smarter Hosting Options <https://blog.smarter.sh/2026/12/12/smarter-hosting-options/>`__ lists what to ask a hosting
partner.

Smarter's security design follows :doc:`ADR-016 <../../adr/016-security>`: use Django's and Kubernetes'
well-maintained protections, and add Smarter's own only where an AI platform needs more. Several other
architecture decisions carry the rest of it:

- :doc:`ADR-038 <../../adr/038-tool-isolation-and-egress>`, tool isolation and egress control: tool
  calls and Extensions run in workers with no credentials; each kind of pod has its own Secret,
  ServiceAccount, Kubernetes Role and IAM role, with only what its code uses; and an egress proxy limits
  the other pods to known hosts.
- :doc:`ADR-030 <../../adr/030-task-queues>`, task queues: its security rules (5 to 9) make Redis's
  password a credential, give each workload its own Redis user, let each worker register only its own
  queue's tasks, and send the infrastructure worker ids, never data.
- :doc:`ADR-007 <../../adr/007-settings>`, settings: a credential is a ``SecretStr`` setting of its own,
  masked in every dump, never logged and never a cache key.
- :doc:`ADR-036 <../../adr/036-account-hierarchy>`, the account hierarchy: what one account may read of
  another's, read-only and downward only.
- :doc:`ADR-035 <../../adr/035-single-page-app>`, the single-page web console: what stays on the backend,
  including sign-in, the apis and the Django admin.

Each Smarter release is a new Docker image, built with the operating system's latest security
updates, and a new Helm chart version. Update regularly, as :doc:`operations/updates` describes.

.. toctree::
   :maxdepth: 1

   security/infrastructure
   security/application
   security/supply-chain
   security/security-faq
