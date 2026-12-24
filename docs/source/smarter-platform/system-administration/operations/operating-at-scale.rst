Operating Smarter at Scale
==========================

This page is for the people who keep a Smarter installation running: who answer tickets about
LLMClients that can't be reached, size the cluster, review its security, and clean up after
customers. It assumes you have read :doc:`/smarter-framework/smarter-on-kubernetes/llmclient-deploy`.


What Grows with Every LLMClient
-------------------------------

The ``smarter`` pods serve every LLMClient, so the compute that you need grows with traffic, not with
the number of LLMClients. The routing does grow with the number of LLMClients:

.. list-table::
   :header-rows: 1
   :widths: 30 20 50

   * - Resource
     - Count
     - What to watch
   * - DNS A records
     - one per deployed LLMClient, plus one per custom host
     - The DNS provider's records-per-zone limit. On Route53, the default quota is 10,000 records per
       hosted zone, and can be raised.
   * - Ingresses
     - one per LLMClient ever deployed, plus one per custom host
     - Traefik keeps a router and a TLS configuration for each one in memory, and reloads them when
       any of them change. Watch Traefik's memory and reload times.
   * - cert-manager Certificates and TLS Secrets
     - one each per Ingress
     - Your ACME certificate authority's rate limits. Let's Encrypt, for example, limits the number of
       new certificates per registered domain per week, so deploying hundreds of LLMClients at once
       can be throttled. cert-manager renews every certificate before it expires, so the renewal
       load is steady, and grows with the number of Ingresses.
   * - Celery tasks
     - about 10 to 15 per deployment, mostly short checks
     - The infrastructure worker's capacity. See below.

Ingresses outlive undeployments (see :doc:`/smarter-framework/smarter-on-kubernetes/llmclient-deploy`), so their number follows the
LLMClients that were ever deployed and not yet deleted, not the ones deployed now.


Lite and Production
-------------------

One setting, ``global.replicaCount``, sizes the platform for the way it is used. The api
(``smarter-api``), the Celery worker (``smarter-worker``), the tool worker (``smarter-worker-tools``),
the Extension worker (``smarter-worker-extensions``) and the egress proxy (``smarter-egress-proxy``) each
start with that many pods, and their autoscalers, the HorizontalPodAutoscalers or, with
``keda.enabled``, KEDA's ScaledObjects, never scale them below it. Their maximums are their own
(``hpa.maxReplicas``, ``keda.workers.<worker>.maxReplicas``), so load still scales them out.

.. list-table::
   :header-rows: 1
   :widths: 15 15 70

   * - Deployment
     - ``global.replicaCount``
     - For
   * - Lite, the default
     - 1
     - Long idle periods, at the lowest cost: a platform that is quiet for days at a time, such as a
       course between its classes. One pod of each serves the first request after a quiet week at once;
       a burst waits a minute or two for the autoscalers to add pods, longer when the cluster autoscaler
       must add a node. With one api pod, a deploy starts the new pod before it stops the old one. If no
       node has room for it, the deploy fails at helm's timeout while the old pod keeps serving.
   * - Production
     - 3
     - Responsiveness under varying load, idle periods included: a class can arrive at once without
       waiting for new pods, and when a spot node is replaced, the pods on the other nodes keep serving.

``smarter-beat`` always runs exactly one pod, since a second scheduler would send every scheduled task
twice. ``smarter-worker-infrastructure`` keeps its own ``workerInfrastructure.replicaCount`` and, with
KEDA, ``keda.workers.workerInfrastructure.minReplicas`` (see below).

smarter-deploy sets it with ``REPLICA_COUNT`` in each environment's settings file,
``installations/<host>.env``, which the deploy action's ``replica-count`` input passes to the chart. With ``helm`` itself:

.. code-block:: bash

   helm upgrade --install smarter oci://ghcr.io/smarter-sh/charts/smarter --set global.replicaCount=3 ...

The saving is in nodes, not pods: the cluster autoscaler removes a node once the pods' requests fit on
fewer nodes. With the chart's default requests, the api's, the workers', Beat's and the egress proxy's
pods request about 1.25 vCPU and 3.4 GiB at 1, and about 3 vCPU and 8.3 GiB at 3.


Sizing the Infrastructure Worker
--------------------------------

Every deployment, undeployment and deletion runs in the ``smarter-worker-infrastructure`` Deployment.
Each pod runs 4 concurrent tasks by default (``workerInfrastructure.concurrency``), and each task shells out to ``kubectl`` and the
AWS CLI, which are CPU bound while they start. That is why the chart gives this worker a CPU limit of 2.

A deployment holds a worker only while it works: its waits (10 minutes for the certificate, up to 4
hours for DNS) are scheduled with Celery's ``countdown``, not slept. So a few infrastructure workers
can carry many deployments in flight. Add replicas (``workerInfrastructure.replicaCount``) when:

- the infrastructure queue's length grows and stays high, for example after ``helm install`` on a new
  cluster, when the init Job deploys every built-in LLMClient at once, or after restoring a database;
- deployments take noticeably longer than the timeline in :doc:`/smarter-framework/smarter-on-kubernetes/llmclient-deploy`.

CPU doesn't show that this worker is behind: its work is bursty and bounded by the cloud's and
cert-manager's speed, and a task that waits uses almost none. So without KEDA it has no
HorizontalPodAutoscaler, and with KEDA it scales on its queue's length (below).


Scaling the Workers on Their Queues
-----------------------------------

With ``keda.enabled`` (issue #1097), every Celery worker scales on the number of tasks waiting in its own
queue, as well as on its pods' CPU: ``smarter-worker``, ``smarter-worker-infrastructure``, and, with the
tool worker, ``smarter-worker-tools`` and ``smarter-worker-extensions``. Each gets a
`KEDA <https://keda.sh/>`__ ScaledObject (``templates/scaledobject-workers.yaml``), which creates and owns
its HorizontalPodAutoscaler. It adds a replica for every ``listLength`` waiting tasks, or when CPU passes
``cpuUtilization``, between ``global.replicaCount`` (see `Lite and Production`_) and ``maxReplicas``
(``keda.workers`` in ``values.yaml``); the infrastructure worker between its own ``minReplicas`` and
``maxReplicas``.
Scaling out is immediate. Scaling in waits for 5 minutes of a shorter queue, and removes one pod a minute
(``keda.behavior``). No worker scales to zero.

- **The metric.** Celery's Redis transport keeps each queue as a list named after it, and with
  ``CELERY_WORKER_PREFETCH_MULTIPLIER = 1`` a worker reserves only the task it runs, so the list's length
  is the backlog. A task sent with a priority would go to a list of its own, which the metric would
  miss; Smarter sends none.
- **KEDA's access.** KEDA's operator reads the lengths as its own Redis user, ``keda``, which may run
  ``LLEN`` and ``TYPE`` on the four queues, through ``EVAL`` (below), and nothing else: it can't read,
  take or add a message. Its password is in
  the Secret ``smarter-redis-keda``, the only Secret that KEDA's operator may read.
  ``make redis-chart-check`` checks the user against the chart's Redis image.
- **Turning it on.** smarter-infrastructure installs the KEDA operator, once per cluster
  (``install_keda``), generates the user's password, and lets KEDA's operator reach Redis. Then set
  ``keda.enabled``. smarter-sh's deploy workflow sets it from ``KEDA_ENABLED`` in its ``env``, which is ``true``.
  The worker's CPU-only HorizontalPodAutoscaler (``hpa-worker.yaml``) is then left out, and the workers'
  Deployments leave their replicas to KEDA.
- **The first deploy with KEDA.** KEDA refuses a ScaledObject for a Deployment that another
  HorizontalPodAutoscaler already scales, and Helm creates the ScaledObjects before it deletes the old
  HPA, so that deploy fails with ``the workload 'smarter-worker' ... is already managed by the hpa
  'smarter-worker'``. Delete the old HPA first, ``kubectl delete hpa smarter-worker -n <namespace>``, then
  deploy. ``smarter-worker`` keeps its replicas in between.
- **KEDA's Redis user.** KEDA's Redis scaler reads a queue's length with a Lua script (``EVAL``) that runs
  ``TYPE``, then ``LLEN``. So the user ``keda`` may run ``EVAL``, ``TYPE`` and ``LLEN``, on the four queues
  only: Redis checks every command that a script runs against the user's ACL.

Delayed tasks wait in the broker (Redis) and in the workers that have reserved them. When a worker
shuts down cleanly, Celery returns its reserved tasks to the queue; when it is killed, the Redis
transport redelivers them after its visibility timeout. Restarting the infrastructure worker in the
middle of deployments delays them, but does not lose them.


The Workers' Memory
-------------------

Every Celery worker process loads Django, every installed app and every task module, about 290 MiB.
The packages that only a few code paths use, such as the Qdrant client and paramiko, are imported by
the functions that use them, so that they aren't in every process (issue #1118).

Each worker's pool is a chart value: ``worker.pool``, ``workerInfrastructure.pool`` and
``workerTools.pool``, with its ``concurrency`` beside it.

- ``prefork``, the default of the operational and infrastructure workers, runs each task in a process of its own. The processes are forked from the
  worker's main process after it has frozen its objects (``gc.freeze()``), so that they go on sharing
  its memory pages: four idle processes use about 360 MiB in all rather than about 1 GiB. A process
  that runs tasks grows from there.
- ``threads``, the tool worker's default, runs the tasks in threads of one process, about 80 MiB less
  per pod at rest with 4 tasks, and more under load. But Celery enforces ``CELERY_TASK_TIME_LIMIT``
  (30 minutes) only with prefork, by killing the process. With threads, a task that hangs holds its
  thread until the pod restarts. Tool calls wait on the network, each kind has a timeout of its own,
  and the app stops waiting for one after at most 10 minutes, so the tool worker uses threads. Document
  loads and data exports use the CPU and memory, and the infrastructure tasks run ``kubectl`` and the
  AWS CLI, so those workers stay prefork, where the time limit stops a task that hangs.

The Extension worker is always prefork, because each Extension call runs in a process of its own.
The app's uvicorn workers (``api.workers``) don't fork: each is a new interpreter of its own, about
300 MiB at rest, so the chart runs one per pod, and the HorizontalPodAutoscaler adds pods.
Lower a worker's ``resources.requests.memory`` to what its pods use once they are running, which the
scheduler places them by.


Security
--------

Who Can Change the Cluster
~~~~~~~~~~~~~~~~~~~~~~~~~~

Smarter changes the cluster with ``kubectl``, using the cloud identity of the pod it runs in. Every pod
that runs the Smarter image has the same environment, so in practice that identity belongs to the
whole platform. Give it the least Kubernetes RBAC that the platform needs, in the environment's
namespace only. For LLMClient deployment, that is:

.. list-table::
   :header-rows: 1
   :widths: 40 60

   * - Resource
     - Verbs
   * - ``ingresses`` (``networking.k8s.io``)
     - ``get``, ``list``, ``create``, ``patch``, ``delete``
   * - ``certificates`` (``cert-manager.io``)
     - ``get``, ``list``, ``delete``
   * - ``secrets``
     - ``get``, ``delete``
   * - ``namespaces``
     - ``get``

:doc:`LLMHosts </smarter-resources/smarter-llmhost>` and self-hosted
:doc:`vector stores </smarter-resources/smarter-vectorstore>` need more (StatefulSets,
PersistentVolumeClaims, Services, pod logs), and the infrastructure inventory lists cluster-scoped
nodes and persistent volumes. Grant those only if you use those features.

Note that checking a deployment reads the TLS Secret with ``kubectl get``, which returns its private
key to the worker. Smarter only checks that the Secret exists, but the permission is to read it.

Who Can Change DNS
~~~~~~~~~~~~~~~~~~

The same identity changes DNS. It needs to read and change records in the API domain's hosted zone
and, for :doc:`Custom Domains </smarter-resources/smarter-custom-domain>`, to create hosted zones
and records in them, and to request and read ACM certificates. Scope the IAM policy to those zones
where you can.

The API domain must have its **own** A record, pointing at the platform's load balancer: every
LLMClient's record is a copy of it. Never point the API domain at the root domain's A record, which
may point at a marketing site or a CDN rather than the platform.

Configuration Secrets
~~~~~~~~~~~~~~~~~~~~~

The Helm chart renders the ``env`` map of ``values.yaml`` into the environment of every pod, as
plain values in the Deployment and Job specs. That map holds the database passwords, the Django secret
key, the Fernet encryption key, the cloud credentials and the LLM providers' API keys. Anyone who can
``get`` the Deployments, Pods or Jobs of the namespace can read all of them. So:

- restrict ``get`` on those resources in the platform's namespace to the people who operate it;
- keep the values file out of version control, or encrypt it;
- prefer short-lived cloud credentials for the pods (for example IAM roles for service accounts on
  EKS) over static access keys, where your installation supports it.

Tenants and Isolation
~~~~~~~~~~~~~~~~~~~~~

Every account's LLMClients run in the same pods, with the same database, and share the same Ingress
controller and load balancer. Isolation between tenants is enforced by the application: each
resource belongs to an account, and a request for a deployed LLMClient is authenticated with that
LLMClient's :doc:`API keys </smarter-platform/system-administration/accounts-and-access/api-keys>`. An LLMClient that has no active API key
is **public**: anyone who knows its URL can prompt it, and its prompts are billed to its account.
Make sure your customers know this before they deploy.

The chart labels every pod ``app.kubernetes.io/application-group``, which the network policies of
the Smarter infrastructure use to allow traffic between the platform's pods. A pod without that
label cannot reach the platform's backing services.

Every LLMClient Ingress uses the ``websecure`` entry point and the ``https-redirect`` middleware, so a
deployed LLMClient is only served over HTTPS. CORS is enforced by Django, not Traefik, from each
LLMClient's ``allowedOrigins``.

Deletion Safety
~~~~~~~~~~~~~~~

The task that deletes an LLMClient's DNS record and Ingress checks that the hostname is
``<name>.<account number>.<API domain>`` for the LLMClient's own account before it deletes anything,
so a malformed or tampered task cannot delete another tenant's, or the platform's, resources.


Monitoring and Logs
-------------------

Deployment tasks log through Smarter's logger, behind `waffle <https://waffle.readthedocs.io/>`__
switches that you turn on in the :doc:`Django admin </smarter-platform/system-administration/tools/django-admin>`:

- ``log_tasks``: every Celery task;
- ``log_llmclient``: LLMClient deployment, undeployment and deletion;
- ``log_infrastructure``: every DNS, certificate and Kubernetes call, including the full manifest
  that is applied.

Every log line of a deployment carries the ``task_id`` of its ``deploy_default_api`` task, so you can
follow one deployment across its rescheduled checks:

.. code-block:: console

   kubectl logs -n smarter-platform-prod deploy/smarter-worker-infrastructure | grep <task_id>

The **infrastructure resource ledger** (``InfrastructureResource``, in the Django admin) records the
DNS records and Kubernetes resources that Smarter creates and destroys. The Celery Beat task
``sync_infrastructure_inventory`` reconciles it every 15 minutes with what actually exists in the
environment's namespace: Ingresses, Certificates, load balancers, volumes, and the cluster's nodes.
Run it on demand with:

.. code-block:: console

   python manage.py sync_infrastructure_inventory

Pod Logs
~~~~~~~~

``kubectl logs`` shows only what a container wrote since it last started, and nothing of a pod
that is gone, e.g. one on a spot node that was replaced. So the Helm chart also keeps the last 72
hours of the logs of the app, the Celery workers, beat and MariaDB, in
`Loki <https://grafana.com/oss/loki/>`__:

- `Grafana Alloy <https://grafana.com/docs/alloy/latest/>`__ (``smarter-alloy``) runs as one pod. It
  tails the pods' logs through the Kubernetes api, with a Role that reads only the pods of its own
  namespace, and labels each line with its ``component`` (``smarter``, ``smarter-worker``,
  ``smarter-worker-infrastructure``, ``smarter-beat`` or ``mariadb``), ``pod`` and ``container``.
- Before a line is stored, Alloy replaces email addresses, IP addresses, bearer tokens, api keys,
  JWTs and passwords with ``<email>``, ``<ip>`` or ``<redacted>``. It leaves what is not a
  credential: a value that Smarter already masked, such as ``"api_key": "****abcd"`` or
  ``mysql://user:******@host``, and code that calls something, such as a traceback's source line
  ``stored_token = self.redis.get(self.name)``. Its rules are ``loki.process "redact"`` in the Helm
  chart's ``values.yaml``, and ``helm/charts/smarter/tests/test_alloy_redact.py`` tests them.
- Loki (``smarter-loki``) runs as one pod, with its data on its own 10Gi gp3 volume, and deletes
  logs older than six months. Nothing is sent to S3 or CloudWatch. It has no authentication, and only
  the pods of the namespace can reach it, on port 3100.

Both are subcharts, ``loki`` and ``alloy`` in ``helm/charts/smarter/values.yaml``. Turn them off with
``--set loki.enabled=false --set alloy.enabled=false``. The namespace's network policies must let
the application group reach Loki, see ``network_policy.tf`` in
`smarter-infrastructure <https://github.com/smarter-sh/smarter-infrastructure>`__.

The platform's staff, and their AI agents, search these logs with the
:ref:`MCPServer's staff-only tools <mcpserver-staff-only-tools>`. You can also
query Loki from a pod in the namespace with `LogQL <https://grafana.com/docs/loki/latest/query/>`__,
e.g. the errors of the Celery workers in the last hour:

.. code-block:: console

   curl -sG http://smarter-loki:3100/loki/api/v1/query_range \
     --data-urlencode 'query={component="smarter-worker"} |= "ERROR"' \
     --data-urlencode 'since=1h'

A failed sign-in to the web console is logged at WARNING, with why it failed (``wrong_password``,
``unknown_account``, ``inactive_account``, ``no_password``, ``invalid_form`` or ``error``) and a
keyed hash of the email address instead of the address
(:py:mod:`smarter.apps.core.account.auth.login_audit`). To find a user's failed sign-ins, compute the hash of
their email address in ``python manage.py shell``:

.. code-block:: python

   from smarter.apps.core.account.auth.login_audit import login_identity

   login_identity("user@example.com")

and search for ``identity=<hash>``.


Troubleshooting a Deployment
----------------------------

Start from the LLMClient's two status fields, then look at the matching resource. Run these commands
with a kubeconfig for the cluster, against the environment's namespace.

.. code-block:: console

   HOST=stackademy.3141-5926-5359.api.platform.example.com
   NS=smarter-platform-prod

   kubectl get ingress $HOST -n $NS
   kubectl get certificate $HOST-tls -n $NS
   kubectl describe certificate $HOST-tls -n $NS      # cert-manager's events and ACME challenge state
   kubectl get secret $HOST-tls -n $NS
   dig +short $HOST

.. list-table::
   :header-rows: 1
   :widths: 35 65

   * - Symptom
     - Likely cause and fix
   * - ``deployed`` is true, both statuses are unchanged, nothing in the worker logs
     - The infrastructure worker isn't consuming ``infrastructure_celery_task_queue``, or the cloud
       isn't ready (``Request is not taskable`` with ``log_tasks`` on). Check the worker's pods and
       its cloud credentials.
   * - TLS status ``Failed`` right away
     - ``kubectl apply`` was rejected. The worker log has kubectl's error: usually RBAC, a missing
       IngressClass, or a kubeconfig that couldn't be written.
   * - TLS status ``Failed`` after about 40 minutes
     - cert-manager didn't issue the certificate. ``kubectl describe certificate`` and the
       cert-manager logs say why: the ClusterIssuer named after the API domain is missing, the ACME
       challenge can't reach the hostname, or the CA rate limited the request.
   * - DNS status ``Failed`` after 4 hours
     - The hostname never resolved. Check that the A record exists in the API domain's zone, and that
       the zone is delegated. A negative answer cached before the record existed can delay resolution
       by the zone's negative-caching TTL.
   * - Works, but the browser rejects the certificate
     - The Secret holds a certificate for another host, or a staging CA's certificate. Delete the
       Certificate and Secret; cert-manager issues a new one from the Ingress.
   * - Requests reach the hostname but return 400
     - Django rejected the ``Host`` header: the host is neither one of the platform's domains nor
       the host of a deployed LLMClient, for example a custom host whose LLMClient was undeployed.

To retry a failed deployment, undeploy the LLMClient and deploy it again. Deploying an LLMClient that
is already deployed does nothing.


Housekeeping
------------

Some resources outlive the LLMClients that needed them, and have to be cleaned up by an operator:

- **Manifests that undeploy.** ``spec.config.prompt.deployed`` defaults to false, so applying an
  LLMClient's manifest without it undeploys the LLMClient. If customers apply manifests from CI, a
  sudden wave of undeployments usually means a manifest lost that line.
- **Undeployed LLMClients keep their Ingress, Certificate and Secret** until they are deleted. That is
  deliberate, so a redeployment is fast, but each one keeps being renewed. Delete them by hand for
  LLMClients that you know won't be redeployed.
- **Custom hosts are never cleaned up.** Neither undeploying nor deleting an LLMClient removes its
  custom host's A record (in the custom domain's zone) or its Ingress, Certificate and Secret. List
  the Ingresses whose host is not under the API domain to find them:

  .. code-block:: console

     kubectl get ingress -n smarter-platform-prod -l app.kubernetes.io/name=smarter \
       -o custom-columns=NAME:.metadata.name --no-headers | grep -v '\.api\.platform\.example\.com$'

- **Stale A records.** Each LLMClient's A record is a copy of the API domain's A record, made when it
  was deployed. If the load balancer is replaced and the API domain's record changes, the copies do
  not follow. Redeploying an LLMClient updates its record; so, at scale, the simplest fix is to keep
  the API domain's record stable (an alias to a load balancer that is not recreated), or to undeploy
  and redeploy the affected LLMClients after the change.
- **Deleted accounts.** Deleting an account deletes its LLMClients, and each deletion queues its own
  cleanup task, with the account number captured beforehand, so the cleanup works after the account
  is gone.

Upgrades and Restores
---------------------

- ``helm upgrade`` performs a rolling update of the ``smarter`` Deployment with
  ``maxUnavailable: 0``, so deployed LLMClients stay reachable. It then runs the init Job, which
  migrates the database and deploys the built-in LLMClients again; those that are already deployed and
  verified need no new resources.
- To upgrade, see :doc:`updates`. To restore the database, see :doc:`backup-and-restore`.
