Security
========

Smarter applies one principle at every level of its stack: each part gets only the access, capabilities
and credentials that its work needs, and nothing more. The network does this with security groups and
Calico's policies between pods. The cloud does it with an IAM role per workload. Kubernetes does it with
a ServiceAccount and Role per kind of pod. The application does it with accounts, permissions, api keys
and guardrails. The compute layer is designed for it too. Rather than one general-purpose worker, the
platform's work is divided among pods that each do one kind of job: the app, the operational worker,
the infrastructure worker, the only one that changes the cluster and DNS, Celery Beat, the Jobs, and
the tool and Extension workers, which run what manifest authors and the LLM choose. Each kind's
credentials, permissions and network access are then matched to that one job. The tool and Extension
workers, for example, hold no credentials at all. The cloud infrastructure, which
`smarter-infrastructure <https://github.com/smarter-sh/smarter-infrastructure>`__ builds with Terraform
on AWS, controls who and what can reach the cluster, its pods and its data. The application and its Helm
chart control what each request, user, API key and LLM tool can do. These pages describe both, as they
are configured when you install as :doc:`../installation/production-deployment` describes, the risk that
Smarter's dependencies carry, and what Smarter leaves to you.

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
