Automated Deployments
=====================

:doc:`../../installation/production-deployment` builds one environment by hand: its infrastructure with
Terraform, then its pods with ``helm install``. Once you run more than one environment, or want every
release installed without a command to run, automate both with the two repositories that the Smarter
Project maintains for that, and that you fork for your own platform:

- `smarter-infrastructure <https://github.com/smarter-sh/smarter-infrastructure>`__ builds the AWS
  resources: one Kubernetes cluster per AWS region, and one namespace per environment, with its DNS zones,
  certificates, email, buckets, IAM roles and Kubernetes Secrets. You apply it with Terragrunt when the
  infrastructure changes.
- `smarter-deploy <https://github.com/smarter-sh/smarter-deploy>`__ installs each release of Smarter in
  every environment, with GitHub Actions, from one settings file per environment.

`smarter-sh/smarter <https://github.com/smarter-sh/smarter>`__ deploys nothing. Each release builds one
Docker image and one Helm chart, the same for every installation in the world, and holds the deploy
action that installs them, because the action must match that release's chart.

.. image:: ../../../_static/deployment/release-and-deploy.svg
   :alt: smarter-sh/smarter's Build workflow releases one signed Docker image, to Docker Hub, and one signed
         Helm chart, to GHCR, for every installation, and sends a release event to smarter-deploy. Your
         smarter-infrastructure builds one EKS cluster per region and one namespace per environment, with its
         DNS zones, buckets, IAM roles and Kubernetes Secrets. Your smarter-deploy holds one settings file per
         environment, and deploys each release to every environment with helm upgrade. The pods pull the one
         image through each region's ECR pull-through cache.
   :width: 100%


Installations and environments
------------------------------

An **installation** is one Smarter platform, with its own users, accounts and data. Its **environments**
are copies of it, such as ``prod`` and a test environment, ``alpha``, each in a namespace of its own. Any
number of installations share a cluster, and a region can have as many as you like. There are two kinds:

.. list-table::
   :header-rows: 1
   :widths: 18 42 40

   * - Kind
     - What it is
     - Hosts and namespaces, in this example
   * - Dedicated
     - One organization's own Smarter, in whichever region is closest to it.
     - ``acme.example.com`` in ``smarter-acme-prod``; ``alpha.acme.example.com`` in
       ``smarter-acme-alpha``
   * - Multi-tenant
     - One shared Smarter per region, named after the region as the AWS console is, with many accounts.
     - ``us-west-2.console.example.com`` in ``smarter-console-prod``;
       ``alpha.us-west-2.console.example.com`` in ``smarter-console-alpha``

Every environment has a platform host, an api host (``api.`` before the platform host) and a ``cdn.``
host. :doc:`../../installation/production-deployment` shows what a request to them meets in AWS.


Set up smarter-infrastructure
-----------------------------

smarter-infrastructure has one folder per AWS region, with the region's cluster and a folder for each
installation on it, whose folders are its environments:

.. code-block:: text

   aws/regions/us-west-2/
   ├── global.hcl          the region, its region code (usw2) and its cluster's name
   ├── stack/              the cluster: VPC, EKS, Traefik, cert-manager, ECR pull-through cache
   ├── acme/               a dedicated installation
   │   ├── installation.hcl    its domain, its zone, the first part of its namespaces
   │   ├── prod/               acme.example.com
   │   └── alpha/              alpha.acme.example.com
   └── console/            the region's multi-tenant installation
       ├── installation.hcl
       └── prod/               us-west-2.console.example.com

Apply them in this order. Each folder is applied on its own, with ``terragrunt plan``, then
``terragrunt apply``:

1. ``aws/shared/console_dns``, once per account, if you run multi-tenant installations: the zone
   ``console.<root domain>``, which every region's console is delegated from.
2. ``aws/regions/<region>/stack``, once per region, with ``terragrunt run --all apply``: the cluster.
3. ``aws/regions/<region>/<installation>/<environment>``, once per environment: its namespace and the
   rest.

To add a dedicated installation, copy an installation's folder and change its ``installation.hcl``. To add
an environment, copy one of the installation's environment folders and change its ``environment``. The
repository's README lists the settings in ``.env`` and what each stack builds.

Each environment's Kubernetes Secrets are made here and never leave the cluster: the database's
passwords, the administrator's, Django's secret key, and the key that encrypts Smarter Secrets in the
database, ``smarter-fernet-encryption-key``. That key is generated once per environment and must never
change, so keep a copy (see :doc:`backup-and-restore`). The deployment reads all of them from the namespace,
and stops if one is missing.


Set up smarter-deploy
---------------------

Fork smarter-deploy. Then, for each environment:

1. **A settings file**, ``installations/<host>.env``, named after the environment's host. It holds what
   isn't secret: the region, the domain, the namespace, the image, the replicas and the features. The
   repository is public, so it holds no secret. An alpha environment's file is a copy of prod's, with
   ``ENVIRONMENT=alpha``:

   .. code-block:: shell

      AWS_REGION=us-west-2
      ROOT_DOMAIN=example.com
      PLATFORM_SUBDOMAIN=acme
      PLATFORM_REGION_SUBDOMAIN=          # the region, e.g. us-west-2, for a multi-tenant console
      NAMESPACE_BASE=smarter-acme
      ENVIRONMENT=prod
      DOCKERHUB_IMAGE=mcdaniel0073/smarter
      API_REPLICA_COUNT=2
      REPLICA_COUNT=1

2. **A GitHub Environment** with the same name as the host (the repository's Settings, Environments), with
   the secrets that differ from one environment to the next. Their values are smarter-infrastructure's
   outputs for the environment:

   .. list-table::
      :header-rows: 1
      :widths: 32 68

      * - Secret
        - Value
      * - ``EKS_CLUSTER_NAME``
        - The region's cluster
      * - ``AWS_ACCESS_KEY_ID``, ``AWS_SECRET_ACCESS_KEY``
        - The environment's deploy user, which may run ``helm upgrade`` in its namespace and nothing else
      * - ``AWS_IAM_ROLE_ARN``
        - The base of the pods' IAM roles, ``…-smarter-irsa``. The deployment gives each kind of pod its
          own role, ``…-smarter-<pod kind>-irsa``
      * - ``AWS_BACKUP_IAM_ROLE_ARN``
        - The nightly database backup's IAM role

3. **The host** in the Deploy workflow's list of hosts, and in its list of every prod environment, in
   ``.github/workflows/deploy.yml``.

Once, for all environments, give the repository the secrets that they share: the LLM providers' API keys,
the Docker Hub login, the branding, the social sign-ins, ``SLACK_BOT_TOKEN`` and ``DEPLOY_NOTIFY_EMAILS``.
The workflow lists them by name, and :doc:`../../configuration` describes each one. A GitHub Environment's secret replaces the repository's secret of the same
name, for that environment.


How a release is deployed
-------------------------

When smarter-sh/smarter's Build workflow releases a version on ``main``, it sends smarter-deploy a
``smarter-release`` event with the release's tag, and Deploy installs it in every prod environment. A fork
doesn't receive that event: start Deploy yourself after each release, or from a workflow of your own.

To deploy one environment, a particular version, or the same version again, start Deploy by hand, from the
Actions tab or with the GitHub CLI, with the environment's host, or ``all`` for every prod environment, and
the release's tag:

.. code-block:: console

   gh workflow run deploy.yml --repo <your account>/smarter-deploy -f host=acme.example.com -f tag=v1.7.0

For each environment, Deploy:

1. reads the environment's settings file, and its GitHub Environment's secrets;
2. checks out smarter-sh/smarter at the release's tag, and runs that release's deploy action, which
3. checks that the release's image exists on Docker Hub, and stops before it touches the cluster if it
   doesn't;
4. reads the namespace's Kubernetes Secrets, writes the Helm values, and runs ``helm upgrade --install``
   with the release's chart. The cluster pulls the image through its ECR pull-through cache.
5. emails ``DEPLOY_NOTIFY_EMAILS`` and posts the version and the changes since the previous release to
   Slack. The init Job emails its own log to the platform's administrator.

Deploy doesn't back up the database first: :doc:`updates` says when to, and how.
