Production Deployment
===================================

On AWS, with smarter-infrastructure, this is what you end up with, from DNS to the pods. On another
Kubernetes cluster, you provide the same pieces yourself.

.. image:: ../../_static/deployment/aws-request-path.svg
   :alt: Your root domain's zone delegates the environment's zone, which delegates its api zone. The platform
         and api hosts, and each deployed LLMClient's host, point to the cluster's Network Load Balancer;
         the cdn host points to CloudFront, which serves static files from S3. The load balancer passes
         traffic to Traefik, which terminates TLS with certificates from cert-manager and routes each host to
         the environment's Ingresses, then to smarter-api and its MariaDB, Redis and Celery workers.
   :width: 100%

A production deployment of Smarter runs on Kubernetes, on any cluster: a cloud provider's managed
Kubernetes, or your own cluster, wherever it runs, including your own data center. At a high level,
you'll be performing the following three steps:

1. **Identify the common settings** that are needed by both the cloud infrastructure and the Kubernetes deployment.
2. **Build the cloud infrastructure**: the Kubernetes cluster, and for each environment its namespace,
   DNS, certificates, email, storage and credentials.
   `smarter-infrastructure <https://github.com/smarter-sh/smarter-infrastructure>`__ builds all of it with
   Terraform on AWS, with Azure and Google Cloud to follow. On another cluster, you provide these yourself.
3. **Deploy the Kubernetes pods**, with the
   `Smarter Helm chart <https://artifacthub.io/packages/helm/project-smarter/smarter>`__: the
   application server, the Celery workers, Celery Beat, MariaDB and Redis.

The infrastructure must exist before the pods are deployed. The Helm chart installs into the
environment's namespace, and reads the database, administrator, email and Django credentials from the
Kubernetes Secrets there.


Step 1: Identify the common settings
------------------------------------

These are the root values used for naming key resources. smarter-infrastructure and the Helm chart each
need them, and they must agree. These values are not easily changed after a deployment, so choose them
carefully.

.. list-table::
   :header-rows: 1
   :widths: 20 24 28 28

   * - Value
     - Example
     - smarter-infrastructure ``.env``
     - Helm values
   * - Root domain
     - ``example.com``
     - ``ROOT_DOMAIN``
     - ``env.SMARTER_PLATFORM_ROOT_DOMAIN``
   * - Platform subdomain
     - ``platform``
     - ``PLATFORM_SUBDOMAIN``
     - ``env.SMARTER_PLATFORM_SUBDOMAIN``
   * - Region subdomain, for a regional installation only
     - ``ca-central-1``, which with the subdomain ``console`` puts the platform at
       ``ca-central-1.console.example.com``
     - the region's folder, ``aws/regions/<aws region>``
     - ``env.SMARTER_PLATFORM_REGION_SUBDOMAIN``
   * - AWS region
     - ``ca-central-1``
     - ``AWS_REGION``
     - ``env.AWS_REGION``
   * - Environment
     - ``prod``, or ``alpha``, ``beta``, ``next``
     - one folder per environment, ``aws/regions/<aws region>/<installation>/<environment>``
     - ``env.SMARTER_ENVIRONMENT``

A Route53 hosted zone for the root domain must already exist in your AWS account.


Step 2: Build the cloud infrastructure
--------------------------------------

smarter-infrastructure builds everything with `Terraform <https://developer.hashicorp.com/terraform>`__
and `Terragrunt <https://terragrunt.gruntwork.io/>`__, a wrapper that applies the same Terraform to
several environments. You don't need to change its code, apart from the one line below. Its
`README <https://github.com/smarter-sh/smarter-infrastructure>`__ and
`Makefile <https://github.com/smarter-sh/smarter-infrastructure/blob/main/Makefile>`__ explain each
command.

.. danger::

   **Running cloud infrastructure costs money.** The cluster, its nodes, the load balancer, CloudFront and
   the rest are billed by AWS from the moment they are created. Review AWS's pricing for each before you
   apply. Expect to spend at least a few hundred US dollars per month for a production deployment,
   and more if you run multiple environments. Delete the infrastructure when you don't need it, with
   ``make destroy`` in smarter-infrastructure.

1. Clone `smarter-infrastructure <https://github.com/smarter-sh/smarter-infrastructure>`__, and run
   ``make`` to create its ``.env``. Fill it in:

   .. list-table::
      :header-rows: 1
      :widths: 34 12 54

      * - Variable
        - Required
        - What it is
      * - ``ROOT_DOMAIN``, ``PLATFORM_SUBDOMAIN``, ``AWS_REGION``
        - yes
        - The common settings, from Step 1.
      * - ``AWS_ACCOUNT_ID``
        - yes
        - The AWS account.
      * - ``AWS_PROFILE``
        - yes
        - The AWS credentials that Terraform runs with, an administrator's.
      * - ``IAM_ADMIN_USER_ARN``
        - yes
        - The IAM user who administers the cluster.
      * - ``MYSQL_ROOT_USERNAME``, ``MYSQL_ROOT_PASSWORD``
        - yes
        - The database server's administrator.
      * - ``DOCKER_USERNAME``, ``DOCKER_PAT``
        - yes
        - A Docker Hub account and access token, for the cluster's image cache.
      * - ``UNIQUE_ID``
        - yes
        - A suffix that makes the cluster's name unique, e.g. the date, ``202602121853``.
      * - ``UPTIME_ALERT_EMAIL``
        - no
        - Where the uptime checks send their alarms.
      * - ``COST_CODE``
        - no
        - A tag on every resource. Default ``smarter``.

2. Each Kubernetes cluster has a folder of its own, ``aws/regions/<aws region>``: its ``global.hcl``
   (the region, the cluster's name, the Terraform state bucket), a ``stack`` folder for the cluster, and
   a folder for each Smarter installation on it. An installation's ``installation.hcl`` holds its
   domain, and each of its folders is an environment: ``ubc/prod`` and ``ubc/alpha`` are
   ``ubc.smarter.sh`` and ``alpha.ubc.smarter.sh``, a dedicated installation, and ``console/prod`` is the
   region's multi-tenant one, ``ca-central-1.console.smarter.sh``. For a region that has no folder, copy
   ``aws/regions/us-east-2`` and change the region's values in its ``global.hcl``.
3. Build the cluster, once: the VPC, the Kubernetes cluster, then its ingress, certificate manager and
   descheduler. ``cd aws/regions/<aws region>/stack && terragrunt run --all apply`` applies them in that
   order.
4. Build each environment. For a new installation, copy ``ubc`` and set the ``subdomain`` in its
   ``installation.hcl``. For a new environment, copy one of the installation's environment folders and
   change its ``environment``. Then
   ``cd aws/regions/<aws region>/<installation>/<environment> && terragrunt apply``. This creates the environment's namespace,
   its Kubernetes Secrets, IAM roles, DNS zones, certificates, SES email, S3 buckets and CloudFront
   distribution.
5. Note three values for Step 3: the cluster's name, the output ``cluster_name`` of the region's
   ``stack/kubernetes``;
   and the IAM roles of the pods, one per kind of pod, and of the nightly database backup, the outputs
   ``smarter_pod_iam_role_arns`` and ``smarter_backup_iam_role_arn`` of
   the environment's folder. Read each with ``terragrunt output <name>`` in its folder.

.. warning::

   Don't build or change these resources by hand. They depend on each other, and Terraform tags each one,
   which is how you find them in your AWS account afterwards.


Step 3: Deploy the Kubernetes pods
----------------------------------

The Helm chart installs Smarter into the environment's namespace. It reads the database, administrator,
email and Django credentials from the Kubernetes Secrets that smarter-infrastructure created there, so
your values file holds only the settings below.

.. tip::

   `smarter-deploy's Deploy workflow <https://github.com/smarter-sh/smarter-deploy/blob/main/.github/workflows/deploy.yml>`__ already does every part of this step, on every
   release, for every installation: it checks out smarter at the release's tag, connects to the
   cluster, and runs that release's deploy action, which writes the values file from GitHub Actions
   secrets and runs ``helm upgrade --install`` with the image from Docker Hub, which the cluster pulls
   through its ECR pull-through cache. Use it as the model for automating your own deployments.

1. On the computer that you run ``helm`` from, connect ``kubectl`` and ``helm`` to the cluster. On AWS:

   .. code-block:: bash

      aws eks update-kubeconfig --region <region> --name <cluster name>

2. On that computer, create a file named ``my-values.yaml``, in any folder.
   The next step passes it to ``helm``. It holds API keys, so don't commit it to a repository.

   **This is the minimum set of values.** On a cluster that smarter-infrastructure built, the deployment needs each
   of these values.

   .. code-block:: yaml

      env:
        SMARTER_ENVIRONMENT: "prod"
        SMARTER_PLATFORM_ROOT_DOMAIN: "example.com"
        SMARTER_PLATFORM_SUBDOMAIN: "platform"
        AWS_REGION: "ca-central-1"
        SMARTER_SUBSYSTEM_K8S_CLUSTER_NAME: "smarter-platform-ca-202602121853"
        SMARTER_PLATFORM_FERNET_ENCRYPTION_KEY: "<a URL-safe base64-encoded 32-byte key>"
        DOCKERHUB_USERNAME: "<DOCKER_USERNAME>"
        DOCKERHUB_PAT: "<DOCKER_PAT>"
      bootstrapSecrets:
        openai_api_key: "<your OpenAI API key>"
      serviceAccount:
        awsRoleArns:
          api: "<smarter_pod_iam_role_arns.api>"
          worker: "<smarter_pod_iam_role_arns.worker>"
          worker-infrastructure: "<smarter_pod_iam_role_arns.worker-infrastructure>"
          job-init: "<smarter_pod_iam_role_arns.job-init>"
        createClusterRole: false
      databaseScheduledBackup:
        awsRoleArn: "<smarter_backup_iam_role_arn>"

   .. list-table::
      :header-rows: 1
      :widths: 42 58

      * - Value
        - What it is
      * - ``env.SMARTER_ENVIRONMENT``, ``_PLATFORM_ROOT_DOMAIN``, ``_PLATFORM_SUBDOMAIN``,
          ``env.AWS_REGION``
        - The common settings, from Step 1.
      * - ``env.SMARTER_SUBSYSTEM_K8S_CLUSTER_NAME``
        - The cluster's name, from Step 2. Smarter deploys LLMClients into it.
      * - ``serviceAccount.awsRoleArns``, ``databaseScheduledBackup.awsRoleArn``
        - The IAM roles, from Step 2: one per kind of pod that calls AWS, with only what it does there,
          and the backup's. Celery Beat and the migrate Job have none. ``createClusterRole: false``:
          smarter-infrastructure has already created the pods' cluster roles.
      * - ``env.SMARTER_PLATFORM_FERNET_ENCRYPTION_KEY``
        - The key that Smarter encrypts Secrets with. Without it, each pod generates its own key, and a
          Secret saved by one pod can't be read by another, or after a restart. smarter-infrastructure
          generates one for each environment, in the namespace Secret
          ``smarter-fernet-encryption-key``, which supersedes this value: set it here only when you
          install the chart without smarter-infrastructure.
      * - ``env.DOCKERHUB_USERNAME``, ``env.DOCKERHUB_PAT``
        - The Docker Hub account from Step 2, which pulls Smarter's image. Only the chart's image-pull
          Secret holds them: unlike the rest of ``env``, they reach no pod's environment.
      * - ``bootstrapSecrets.openai_api_key``
        - OpenAI is the default LLM provider, and the example resources and Stackademy use it. Each key
          under ``bootstrapSecrets`` becomes a Smarter Secret of that name, owned by the Smarter admin. The
          chart puts them in the Kubernetes Secret ``smarter-bootstrap-secrets``, which only the init job
          mounts, and ``manage.py initialize_bootstrap_secrets`` creates the Smarter Secrets from it. No
          other pod receives them, as environment variables or files.

   **What else can go in the file.** Five kinds of values, each to change a default or turn on a feature:

   .. list-table::
      :header-rows: 1
      :widths: 22 30 48

      * - Kind
        - In the file
        - Where to find the names
      * - Smarter settings
        - ``env.SMARTER_<SETTING>``
        - The chart's `values.yaml <https://github.com/smarter-sh/smarter/blob/main/helm/charts/smarter/values.yaml>`__ lists every one, with its default, spelled exactly as your file must spell
          it. ``SMARTER_PLATFORM_ROOT_DOMAIN`` sets the setting ``platform_root_domain``, and so on, which
          :doc:`../../smarter-framework/developer-reference/smarter-settings` describes.
      * - Resource types, on or off
        - ``env.SMARTER_APP_<APP>_ENABLE``
        - :ref:`sam-app-feature-flags`, in :doc:`../configuration`.
      * - Django settings
        - ``env.DJANGO_<SETTING>``
        - Any setting of Django, or of a Django package that Smarter uses:
          `Django's settings reference <https://docs.djangoproject.com/en/6.0/ref/settings/>`__. Yours
          replaces Smarter's value outright; read :doc:`../overrides` first.
      * - The chart's own options
        - top-level keys, e.g. ``app``, ``hpa``, ``worker``, ``beat``, ``databaseInit``,
          ``databaseScheduledBackup``, ``slackBot``, ``bootstrapSecrets``
        - The chart's `values.yaml <https://github.com/smarter-sh/smarter/blob/main/helm/charts/smarter/values.yaml>`__: replicas, resources, autoscaling, the init job, the nightly backup, and the
          Slack bot.
      * - MariaDB and Redis
        - ``mariadb.*``, ``redis.*``
        - The Bitnami charts that the chart installs them with:
          `mariadb <https://artifacthub.io/packages/helm/bitnami/mariadb>`__ and
          `redis <https://artifacthub.io/packages/helm/bitnami/redis>`__.

   The Smarter settings that most deployments add:

   .. list-table::
      :header-rows: 1
      :widths: 42 58

      * - Value
        - What it is
      * - ``env.SMARTER_PLATFORM_EMAIL_ADMIN``
        - The administrators' email address.
      * - ``env.SMARTER_PLATFORM_BRANDING_*``
        - Your organization's name, address, support email, contact URL and logo, as the web console and
          its emails show them. Unset, they show The Smarter Project's.
      * - ``bootstrapSecrets.anthropic_api_key``, ``gemini_api_key``, ``mistral_api_key``, ...
        - The other LLM providers. The chart's ``values.yaml`` lists every Secret name.
      * - ``bootstrapSecrets.google_maps_api_key``, ``tavily_api_key``, ``brave_search_api_key``,
          ``pinecone_api_key``
        - Tools and vector stores that the example resources use.
      * - ``env.SMARTER_SUBSYSTEM_SOCIAL_AUTH_*``
        - Sign-in with Google, GitHub or LinkedIn.
      * - ``env.SMARTER_SUBSYSTEM_SLACK_BOT_TOKEN``, ``databaseInit.notifySlackChannel``
        - The init job's and the nightly backup's notices in Slack.
      * - ``env.SMARTER_SUBSYSTEM_SLACK_ACTIVITY_CHANNEL``
        - The Slack channel, e.g. ``smarter``, whose newest messages the dashboard's Latest Runtime Activity
          shows. The worker reads it with the bot token, which then needs the scopes
          ``channels:history`` and ``channels:read``. Unset, the widget is hidden.
      * - ``env.SMARTER_SUBSYSTEM_SLACK_ACTION_CHANNELS``
        - The Slack channels, comma-separated, e.g. ``registrar,front-desk``, to which an LLMClient's
          ``actions.slack`` may post. The bot must be a member of each, and needs the scope ``chat:write``.
          Unset, no LLMClient posts to Slack.
      * - ``env.SMARTER_AGENT_MAX_DEPTH``
        - How many LLMClients one chat's question may pass through, each asking the next with its
          ``agents``. Unset, 2: the chat's LLMClient may ask another, which may ask a third. 0 turns it off.
      * - ``env.SMARTER_LLM_MAX_CONTEXT_TOKENS``
        - The most tokens of a conversation that one request sends the LLM. A longer conversation is
          compacted: old tool results are cleared, and older turns are summarized. Unset, 32000. An
          LLMClient's ``compaction.maxContextTokens`` replaces it.
      * - ``env.SMARTER_LLM_DEFAULT_CONTEXT_WINDOW``
        - The context window, in tokens, of a model whose window Smarter doesn't know yet. Unset, 128000.
      * - ``env.SMARTER_SUBSYSTEM_SQL_BACKUP_PASSWORD``
        - A read-only database account for the nightly backup. Unset, the backup uses the root account.
      * - ``env.SMARTER_PLATFORM_JOURNAL_RETENTION_MONTHS``
        - How many months the journal keeps its entries, and the usage reports their detail. Unset, 12.

3. Install the chart into the environment's namespace, ``smarter-<subdomain>-<environment>``:

   .. code-block:: bash

      helm upgrade --install smarter oci://ghcr.io/smarter-sh/charts/smarter \
        --version <chart version> \
        --namespace smarter-platform-prod \
        --values my-values.yaml \
        --timeout 900s

   The chart versions are listed on
   `Artifact Hub <https://artifacthub.io/packages/helm/project-smarter/smarter>`__. To upgrade, run the
   same command with the new version.

On a fresh install, the pods wait until the chart's init job has created and migrated the database. The
init job then runs ``manage.py initialize_platform``, which creates the administrator, the built-in
providers, the example resources and Stackademy. See
:doc:`../../smarter-framework/smarter-on-kubernetes`.

When it's done, sign in at ``https://<subdomain>.<root domain>/``, e.g. ``https://platform.example.com/``,
as ``admin``, with the password in the Kubernetes Secret ``smarter-admin``:

.. code-block:: bash

   kubectl get secret smarter-admin -n smarter-platform-prod \
     -o jsonpath='{.data.SMARTER_ADMIN_PASSWORD}' | base64 --decode

.. figure:: https://cdn.smarter.sh/images/example-kubernetes-deployment.png
  :alt: Example Kubernetes Deployment
  :align: center
  :width: 100%
  :class: img-bottom-margin

To install every later release without these commands, in this environment and any others, see
:doc:`../system-administration/operations/automated-deployments`.

What the running platform uses
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

With the chart's default of one replica of each (``global.replicaCount: 1``, the lite deployment; see
:doc:`/smarter-platform/system-administration/operations/operating-at-scale`), the platform's own pods reserve 1.2 vCPU,
their CPU requests, which decide how many pods fit on a node. Idle, they use about 2.1 GiB of memory:

.. list-table::
   :header-rows: 1
   :widths: 28 9 29 12 22

   * - Pod
     - Replicas
     - Processes
     - CPU request
     - Memory per pod, idle
   * - ``smarter-api``
     - 1
     - one uvicorn worker
     - 250m
     - about 340 MiB
   * - ``smarter-worker``
     - 1
     - Celery prefork, 5 children
     - 250m
     - about 590 MiB, after running the deploy's tasks
   * - ``smarter-worker-infrastructure``
     - 1
     - Celery prefork, 4 children
     - 250m
     - about 400 MiB
   * - ``smarter-worker-tools``
     - 1
     - Celery threads, 4 threads in one process
     - 250m
     - about 280 MiB
   * - ``smarter-worker-extensions``
     - 1
     - Celery prefork, 2 children, one per Extension call
     - 100m
     - about 310 MiB
   * - ``smarter-beat``
     - 1
     - one
     - 100m
     - about 270 MiB

A pod's memory grows with the work it has done, and Python rarely returns memory to the operating system,
so a pod that has run tasks or served requests stays above its size at start: ``smarter-worker``, which ran
the init job's tasks, started at about 370 MiB, and ``smarter-api`` at about 280 MiB. With
``global.replicaCount: 3``, the production deployment, the api, ``smarter-worker``, the tool worker and the
Extension worker each run three of these pods.

The init job uses about 300 MiB while it runs. MariaDB (about 330 MiB), Loki (about 75 MiB), Alloy (about
65 MiB), the Slack bot (about 25 MiB), Redis (about 15 MiB) and the egress proxy (under 10 MiB) add the
rest.

Each Python process that loads Smarter costs about 290 MiB, so the number of processes per pod sets most
of this. That's why each app pod runs one uvicorn worker, and the chart scales the app with replicas
(``hpa``) rather than with workers per pod. The tool worker runs Celery's ``threads`` pool, because its
tasks wait on the network. The prefork workers' children share their parent's memory, which Smarter
freezes out of the garbage collector's reach before the pool forks. Packages that few code paths need,
such as the vector store and SSH clients, are imported where they are used, not at startup.

**How many nodes.** Kubernetes places pods by what they request, not by what they use, so the chart's
requests (``resources`` in each pod's section of ``values.yaml``), not the table above, decide how many
nodes an environment needs. With the chart's defaults, one environment at rest requests:

.. list-table::
   :header-rows: 1
   :widths: 30 16 16 38

   * - Node pool
     - Nodes for one environment
     - Approximate monthly cost
     - What decides it
   * - The cluster's shared pool: spot instances of 2 vCPU and 8 GiB, e.g. t3.large (1.93 vCPU, 6.91 GiB
       and 20 pods allocatable), with ``global.replicaCount: 1``, the default
     - 0.73
     - about $16
     - CPU. The app, Celery and Beat pods, the egress proxy, Alloy, the bastion and the Slack bot request
       1.41 vCPU, 3.87 GiB and 10 pods: 0.73 nodes' CPU, 0.56 nodes' memory, and 0.50 nodes' pods. The
       Celery workers request 2.38 GiB of it.
   * - The same shared pool, with ``global.replicaCount: 3``, the production deployment
     - 1.66
     - about $36
     - CPU. The same pods, with three of the app, each Celery worker but the infrastructure one, and
       the egress proxy, request 3.21 vCPU, 8.73 GiB and 20 pods: 1.66 nodes' CPU, 1.26 nodes' memory,
       and 1.00 nodes' pods. The Celery workers request 5.88 GiB of it.
   * - The environment's stateful pool: one on-demand t3.medium
     - 1.00
     - about $34
     - Fixed. MariaDB, Redis and Loki, which must not move when a spot node is reclaimed.

The costs are in US dollars, in ca-central-1, for 730 hours a month: a t3.large on spot at about $0.030 an
hour (about $22 a month, against $68 on-demand), and a t3.medium on-demand at $0.0464 an hour. Spot prices
change by the hour and by availability zone, and the cluster bills whole nodes, so a lone lite environment
pays for at least one shared node, about $22. They leave out the EKS control plane, the load balancer, EBS
volumes, data transfer and Route53.

So each environment has a baseline cost of around $50 a month.

These figures leave out the DaemonSets that run on every node (the VPC CNI, kube-proxy and the EBS CSI
driver), which take a little of each node's CPU and a few of its pod slots. At rest, a lite environment
fits on one shared node with room for two more pods, enough for a small burst; a bigger one, or a deploy,
which starts each new pod before it stops the old one, needs a second. Plan for one or two shared nodes for a lite environment,
at least two for a production one, and one stateful node for either. Every other environment on the same
cluster adds its own share of the shared pool and its own stateful node. smarter-infrastructure sets the
instance types and the shared pool's minimum and maximum size; the cluster autoscaler adds and removes
shared nodes between them.

Under load, the autoscalers add replicas, the app's ``hpa`` and each worker's ``keda.workers``, and each
replica needs room on a shared node for what it requests:

.. list-table::
   :header-rows: 1
   :widths: 40 20 20 20

   * - Pod
     - CPU request
     - Memory request
     - Share of a t3.large
   * - ``smarter-api``
     - 0.25 vCPU
     - 0.63 GiB
     - 0.13
   * - ``smarter-worker``
     - 0.25 vCPU
     - 0.88 GiB
     - 0.13
   * - ``smarter-worker-infrastructure``
     - 0.25 vCPU
     - 0.63 GiB
     - 0.13
   * - ``smarter-worker-tools``
     - 0.25 vCPU
     - 0.44 GiB
     - 0.13
   * - ``smarter-worker-extensions``
     - 0.10 vCPU
     - 0.44 GiB
     - 0.06

A pod's share is the larger of its CPU and its memory, as a fraction of the node's allocatable. Each
deploy also needs room for a while: the init job, and the new pods that a rolling update starts before it
stops the old ones.


Trouble Shooting
------------------

Permissions and naming are the two most common causes of deployment problems. The Kubernetes Ingress
manifest below holds eleven names, made by either Terraform or Smarter, that have to agree.

.. figure:: https://cdn.smarter.sh/images/naming-example.png
  :alt: Example Kubernetes Ingress Manifest
  :align: center
  :width: 100%
  :class: img-bottom-margin

How resources are named
~~~~~~~~~~~~~~~~~~~~~~~

smarter-infrastructure and Smarter derive the names of a broad range of resources from the common
settings in Step 1. The names must agree, or the deployment fails. In these examples, the root
domain is ``example.com`` and the platform subdomain ``platform``.

.. list-table::
   :header-rows: 1
   :widths: 24 42 34

   * - Resource
     - Name
     - prod / alpha
   * - Kubernetes cluster
     - ``smarter-<region code>-<UNIQUE_ID>``
     - one per region, for every environment in it
   * - Kubernetes namespace
     - ``smarter-<subdomain>-<environment>``
     - ``smarter-platform-prod``
   * - Platform domain, and S3 bucket
     - ``<subdomain>.<root>``; ``<environment>.<subdomain>.<root>`` outside prod
     - ``platform.example.com`` / ``alpha.platform.example.com``
   * - API domain
     - ``api.<subdomain>.<root>``; ``<environment>.api.<subdomain>.<root>`` outside prod
     - ``api.platform.example.com`` / ``alpha.api.platform.example.com``
   * - CDN domain
     - ``cdn.<platform domain>``
     - ``cdn.platform.example.com``
   * - Backup and export buckets
     - ``backups.<platform domain>``, ``exports.<platform domain>``
     - ``backups.platform.example.com``
   * - IAM roles
     - ``<namespace>-smarter-<pod kind>-irsa``, one per kind of pod that calls AWS, and
       ``<namespace>-smarter-backup-irsa``
     - ``smarter-platform-prod-smarter-api-irsa``
   * - Database and its user
     - the namespace, with ``_`` for ``-``
     - ``smarter_platform_prod``

The region code is a short name for the AWS region, e.g. ``use2`` for us-east-2, set in the region's
``aws/regions/<region>/global.hcl`` in smarter-infrastructure. The first cluster, in ca-central-1, keeps
the name it was built with, ``smarter-<subdomain>-ca-<UNIQUE_ID>``, because renaming a cluster replaces it.

IAM roles, unlike namespaces, are global to the AWS account, so an installation whose namespace exists in
more than one region, such as a multi-tenant console in each region, adds the region code to them:
``smarter-console-prod-use2-smarter-api-irsa``. A dedicated installation lives in one region, and its
role names have no region code.
