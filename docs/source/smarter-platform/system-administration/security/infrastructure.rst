Infrastructure Security
=======================

How the cloud infrastructure that
`smarter-infrastructure <https://github.com/smarter-sh/smarter-infrastructure>`__ builds with
Terraform on AWS controls who and what can reach the cluster, its pods and its data: the network,
identities and permissions, and the containers. It describes a platform installed as
:doc:`../../installation/production-deployment` describes.

Network
-------

.. image:: ../../../_static/security/network-traffic.svg
   :alt: Users and clients on the internet look up each host in Route53, which has one record per host and no
         wildcard, and connect to one Network Load Balancer in the VPC's public subnets, on ports 80 and 443 only.
         It passes TCP to Traefik in the private subnets, which terminates TLS with a certificate from Let's
         Encrypt, redirects HTTP to HTTPS, sets HSTS and CORS, and forwards plain HTTP to smarter-api on port 8000.
         Calico, on every node, enforces the platform namespace's network policies, so only the platform's pods
         reach MariaDB and Redis. Besides smarter-api, the namespace runs smarter-worker,
         smarter-worker-infrastructure, beat, the init, migrate and backup Jobs, the bastion, and the tool
         workers, smarter-worker-tools and smarter-worker-extensions. The pods leave through a NAT gateway, to LLM
         providers and APIs, and reach S3 through a gateway endpoint.
   :width: 100%

The VPC
~~~~~~~

smarter-infrastructure creates the VPC, ``192.168.0.0/20``, with public, private, database and intra
subnets in each availability zone. The EKS control plane and every node are in the **private
subnets**, with no public IP address, and reach the internet through a NAT gateway. Only the load
balancer is in the public subnets. An S3 gateway endpoint keeps the pods' S3 traffic, including
image pulls, inside AWS's network.

The cluster's API endpoint is reachable both from inside the VPC and publicly, authenticated by
AWS IAM. Restrict its public access to your own addresses (``endpoint_public_access_cidrs`` of the
EKS module) if your policies require it.

Ingress: one load balancer, Traefik and TLS
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Every request from the internet reaches the cluster through one AWS **Network Load Balancer**, on
ports 80 and 443 only, and goes to the **Traefik** ingress controller, in its own ``traefik``
namespace. With the web application firewall on (below), requests for the platform and API hosts pass
through it first.

- **TLS terminates at Traefik**, with a certificate per host that cert-manager obtains from Let's
  Encrypt, by DNS-01 challenge against Route53. Traefik forwards the request to the app as plain
  HTTP inside the cluster, with ``X-Forwarded-Proto``. Traefik trusts the forwarded and proxy
  protocol headers only from the VPC's addresses, so a client can't forge them.
- **HTTP is redirected to HTTPS** (301), and **HSTS** is set, by Traefik middlewares, for every host
  in one place, deployed LLMClients and custom domains included. ``includeSubDomains`` and
  ``preload`` stay off, because deployed LLMClients live under the platform's domains.
- **CORS** headers are set by a Traefik middleware for the platform's and the API's domains, and by
  Smarter's own middleware (see :doc:`application`).
- **No wildcard DNS.** Each deployed LLMClient gets its own DNS record in a Route53 hosted zone, its
  own Ingress that answers only for its own host name, and its own certificate. A request for an
  undefined subdomain reaches nothing, which prevents subdomain takeover.

.. raw:: html

   <img src="https://cdn.smarter.sh/images/aws-route53-api-hosted-zone.png"
        style="width: 100%; height: auto; display: block; margin: 0 0 1.5em 0; border-radius: 0;"
        alt="Smarter AWS Route53 Hosted Zone for Deployed LLMClients"/>

Web application firewall: CloudFront and AWS WAF
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

smarter-infrastructure can put a web application firewall (WAF), Amazon CloudFront with **AWS WAF**,
in front of the platform and API hosts, which serve the web console, the REST API and the MCP server.
It checks each request against AWS's managed rules, for common web attacks, SQL injection, addresses
with a bad reputation and bots, and limits how many requests one address may send. Deployed
LLMClients, LLMHosts and custom domains go straight to the load balancer, where Traefik's and
Smarter's own rules protect them.

It is off by default. Turn it on with the Terraform setting ``edge_waf_enabled``. At first it only
counts and logs the requests that it would have blocked, because a legitimate request, such as a chat
prompt with code in it, can look like an attack. Read the log, turn off any rule that matches
legitimate traffic, then set ``edge_waf_mode`` to ``block``. Deploy Smarter right after you turn the
firewall on or off, so that the app knows whether to expect it. See "Cluster Prerequisites" in
:doc:`/smarter-framework/smarter-on-kubernetes` for the settings that go with it.

Node security groups
~~~~~~~~~~~~~~~~~~~~

With ``enable_enhanced_security`` (on, in smarter-infrastructure's ``aws/regions/<aws region>/stack/stack.hcl``), the
nodes' security group replaces the EKS module's recommended rules with a narrower set:

- **Ingress:** traffic from inside the VPC (the load balancer, the control plane's kubelet calls on
  10250, DNS), the NodePort range from the load balancer, and ICMP "fragmentation needed", for path
  MTU discovery.
- **Egress:** node-to-node traffic, HTTP and HTTPS, DNS, NTP, SMTP (25 and 587), and replies on
  ephemeral ports.

There is no SSH access to the nodes. Administrators reach the cluster with ``kubectl``, authenticated
by IAM, and reach a shell with the bastion pod (below).

Pod network policies: Calico
~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Security groups apply to whole nodes. To control traffic between **pods**, smarter-infrastructure
installs `Calico <https://docs.tigera.io/calico/latest/about/>`__ (the Tigera operator) in
**policy-only mode**: the AWS VPC CNI still gives every pod its VPC address, and Calico's agent on
each node enforces Kubernetes NetworkPolicies with iptables rules. It then creates these policies in
the platform's namespace:

- **Default deny,** for ingress and egress, for every pod in the namespace. Traffic flows only where
  a policy below allows it.
- **Ingress to the application's pods** (the app, the Celery workers, beat, the init Job and the
  bastion) from pods in the same namespace, and from the Traefik namespace on the app's port only.
- **MariaDB** accepts connections on 3306, and **Redis** on 6379, only from the application's pods
  and the tool workers.
- **Egress from the application's pods** only to MariaDB, Redis and Loki in the namespace, the egress
  proxy on 4750, DNS in ``kube-system``, and the Kubernetes api in the VPC. They reach the internet
  only through the egress proxy where smarter-infrastructure's ``close_direct_egress`` is ``true``.
  Where it is ``false``, the default, they may also connect directly to any address on HTTPS (443),
  HTTP (80), SMTP (587) and MySQL (3306).
- **The bastion pod** may also reach the internet on 80 and 443, for package updates, and the
  **Slack bot** its public addresses on 443. Neither uses the egress proxy.
- **The tool workers** (application-group ``smarter-tools``: ``smarter-worker-tools`` and
  ``smarter-worker-extensions``) may reach Redis, MariaDB's port, DNS, and the internet's public
  addresses on 443, 80, 3306 and 6333 (Qdrant Cloud), but no private or link-local address. Nothing
  may connect to them. See :doc:`/smarter-framework/smarter-on-kubernetes/tool-worker`.
- **The egress proxy** (application-group ``smarter-egress``, off until ``egressProxy.enabled``)
  accepts the application's pods on 4750, and may reach DNS and the internet's public addresses on
  443 and 80. See :doc:`/smarter-framework/smarter-on-kubernetes/egress-proxy`.

.. image:: ../../../_static/security/pod-network-policies.svg
   :alt: In the platform's namespace, default-deny-all blocks all traffic. Traefik may reach the application's pods
         on port 8000 only. The application's pods (smarter-api, the Celery workers, beat, the Jobs and the bastion)
         may reach each other, MariaDB on 3306, Redis on 6379, Loki on 3100 and 9095, the egress proxy on 4750,
         DNS in kube-system, and, unless close_direct_egress is true, the internet on 443, 80, 587 and 3306. The egress proxy, off until it is
         enabled, may reach DNS and the internet's public addresses on 443 and 80. The tool workers may reach
         Redis, MariaDB's port, DNS and the internet's public addresses on 443, 80, 3306 and 6333, and nothing
         may connect to them. A pod in another namespace, or without the chart's labels, can reach nothing.
   :width: 100%

The policies select pods by their labels, ``app.kubernetes.io/application-group`` and
``app.kubernetes.io/name``, which the Helm chart sets. A pod without them can't talk to anything,
so keep them on any pod that you add. The policies are created for the namespace named in
smarter-infrastructure's ``stack.hcl`` (the ``prod`` environment's); add the same policies to any
other environment's namespace that needs them.

The policies limit movement inside the cluster. They stop code from sending data out over HTTPS only
together with the egress proxy: ``close_direct_egress`` leaves the proxy as the only way out, and the
proxy refuses the hosts that aren't on its allowlist once its action is ``enforce``. See
:doc:`supply-chain`.


Identity and Access
-------------------

AWS: roles, not access keys
~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. image:: ../../../_static/security/aws-identity.svg
   :alt: The platform's pods each run as their own ServiceAccount, smarter-<pod>, which assumes its own IAM
         role, <namespace>-smarter-<pod>-irsa. Only the infrastructure worker changes Route53, ACM and LLMHost node
         groups; the app and the init Job use the environment's bucket; the worker, the data exports bucket.
         Celery Beat and the migrate Job have no role. The bastion runs as the default ServiceAccount, without a
         token or a role, and the tool workers, smarter-worker-tools and smarter-worker-extensions, as
         smarter-tools, without a token, a role or an AWS key. Kubernetes permissions come from RBAC: a Role per kind of pod in the
         namespace, where only the infrastructure worker writes or reads Secrets, and each kind's own cluster-wide
         reads. The nightly backup runs as smarter-backup, whose role may only write to
         backups/sql/. Two IAM users still have access keys: the deploy user, which GitHub Actions uses to push the
         image and run helm in the namespace, and the SMTP user, whose SES SMTP password the pods use to send email.
   :width: 100%

The platform's pods call AWS's APIs with **no access keys**. They get short-lived credentials from IAM roles,
with `IAM Roles for Service Accounts <https://docs.aws.amazon.com/eks/latest/userguide/iam-roles-for-service-accounts.html>`__
(IRSA): the chart annotates each ServiceAccount with its role, and EKS hands its pods credentials for
that role only. Each environment has its own roles, so ``alpha`` can't touch ``prod``'s buckets or
node groups.

- ``<namespace>-smarter-<pod>-irsa``, one role per kind of pod, each trusted by its own ServiceAccount
  only, with only what its code does in AWS:

  - ``smarter-worker-infrastructure``: Route53 and ACM, for deployed LLMClients' and custom domains' DNS
    and certificates; LLMHost node groups, which it may create only with the environment's tag and change
    only by the environment's name prefix; and read access to the cluster's status, for the inventory.
  - ``smarter-api``, the app: read access to the cluster's status, and the environment's bucket (profile
    images, Provider logos, static files). It can't change DNS, certificates or node groups. It may also
    assume the roles that operators create in their own AWS accounts for
    :doc:`FileLibraryPlugins </smarter-resources/llmtool/plugin/file-library>`, only with an external id
    that Smarter generated (below).
  - ``smarter-worker``: the data exports bucket, whose downloads it signs. Nothing else.
  - ``smarter-job-init``: Route53, for the platform's own DNS records, read access to the cluster's status,
    and the environment's bucket (static files, Provider logos).
  - Celery Beat and the migrate Job make no AWS call, and have no role.
- ``<namespace>-smarter-backup-irsa``, the ServiceAccount ``smarter-backup`` (the nightly backup):
  write-only access to ``backups/sql/`` in the backup bucket. It can't read or delete a backup, so a
  compromised backup pod can't destroy earlier ones. It may also write a log too large to email to
  ``job-logs/`` in the environment's bucket.
- The cluster's own components (the VPC CNI, the EBS CSI driver, cert-manager, the cluster autoscaler)
  each have their own IRSA role too.

A FileLibraryPlugin reads an operator's S3 bucket through an IAM role in the operator's account, which
trusts the platform's account (the plugin's status shows it as ``platformAccountId``) with the external
id that Smarter generated for that plugin. The tool call runs in the app, so the ``smarter-api`` role
needs permission to assume such roles. This statement allows it only with an external id that starts
with ``smarter-``, so the role can't be used to borrow roles that were set up for anything else:

.. code-block:: json

   {
     "Sid": "AssumeFileLibraryRoles",
     "Effect": "Allow",
     "Action": "sts:AssumeRole",
     "Resource": "arn:aws:iam::*:role/*",
     "Condition": { "StringLike": { "sts:ExternalId": "smarter-*" } }
   }

Without it, every FileLibraryPlugin finds no files, and the app logs ``AccessDenied`` for ``AssumeRole``.

Two IAM users with access keys remain, each with one narrow job: the environment's **deploy user**,
whose key the GitHub Actions Deploy workflow uses to run ``helm`` in that
environment's namespace only, and the **SMTP user**, which may only send email through SES. The pods
send the platform's email with the SMTP user's SES SMTP password, which smarter-infrastructure puts in
the Kubernetes Secret ``aws-ses-config``; it is the one AWS credential that the pods hold. Both
users' secret keys are in the Terraform state. Rotate them by tainting the access key resource and applying.

Kubernetes RBAC
~~~~~~~~~~~~~~~

Each kind of pod runs as its **own ServiceAccount**, ``smarter-<pod>``, with a Role in its own namespace
(the chart's ``rbac.yaml``) that allows only what its code does:

- ``smarter-worker-infrastructure`` makes every change to the cluster, from the infrastructure queue: the
  Ingresses, certificates and TLS Secrets of deployed LLMClients, and the Deployments, StatefulSets,
  Services, Secrets and volumes of LLMHosts and vectorstores. It is the only one that may read a Secret.
- ``smarter-api``, the app, only reads: pods, their logs, events and metrics, Deployments, StatefulSets
  and volumes, for status pages and logs. The web console's superuser terminal runs a shell in this pod,
  with its token, so a terminal user can't change the cluster or read a Secret either.
- ``smarter-job-init`` may create and update the LLMClients' Ingresses that ``initialize_platform``
  retargets, and list Services, Ingresses and certificates for the inventory.
- ``smarter-worker`` only reads its namespace, when it starts. Celery Beat, the migrate Job and the
  backup mount no token at all.

Their only cluster-wide permissions are reads, each kind's own: its namespace, nodes,
PersistentVolumes and node metrics, in ClusterRoles that smarter-infrastructure creates
(``serviceAccount.createClusterRole: false`` in the chart's values). The deploy user's EKS access
entry is also limited to the environment's namespace.


Pods and Containers
-------------------

- **Non-root, read-only.** Every pod that runs the Smarter image runs as ``smarter_user`` (uid 1000),
  with ``runAsNonRoot``, a read-only root filesystem, every Linux capability dropped, no privilege
  escalation, and the ``RuntimeDefault`` seccomp profile. The few directories that the processes
  write are ``emptyDir`` volumes.
- **Settings in a Secret.** The chart stores the pods' environment, API keys and passwords included,
  in a Kubernetes Secret that every pod reads with ``envFrom``, so they aren't written into pod
  specs. The database, administrator and Django credentials come from Secrets that
  smarter-infrastructure generates in the namespace.
- **Images.** Every installation runs the same Smarter image, from Docker Hub. The cluster pulls it,
  and every third-party image, through an ECR pull-through cache, which scans Docker Hub's images for
  vulnerabilities. Each release's Smarter image
  and Helm chart are signed with Cosign, and the image carries a software bill of materials. See
  "Verifying a release" in :doc:`supply-chain`.
- **The bastion pod** is the one place for a shell with the platform's environment, reached with
  ``kubectl exec``, which needs the cluster's IAM credentials.
- **The web console's Terminal**, a shell inside the app's container for superusers, is off by
  default. Leave ``SMARTER_APP_DASHBOARD_WEB_CONSOLE_TERMINAL_ENABLE`` unset in production unless
  you need it: the shell runs with the server's credentials.


What Smarter Doesn't Provide
----------------------------

Smarter and smarter-infrastructure don't set up the following. Add them with your own AWS account's
tools if your policies require them:

- **AWS Shield Advanced**, Amazon's paid protection against large denial-of-service attacks.
- **Threat detection and account auditing:** GuardDuty, CloudTrail, Security Hub.
- **Malware scanning** of uploaded files.
- **Encryption at rest with your own KMS keys**, for Kubernetes Secrets and the database's volume
  (see Data Protection, in :doc:`application`).
