ADR-038: Tool Isolation and Egress Control
==========================================

Status
------
Accepted. Phases 1 and 2 are implemented, and smarter-sh's deploy runs the tool worker. Phase 0's
inventory of the code is done; its inventory of live traffic waits for phase 4's proxy. Phase 3 is in
progress (issue #1084): each credential says which kinds of pod hold it, and pods report the ones they
hold but don't use. Phase 4 is in progress (issue #1085): the chart deploys the proxy in report mode,
and decision 1 is implemented: a custom Provider's endpoint is called through the tool worker.

Context
-------
:doc:`../smarter-platform/system-administration/security/supply-chain` lists two weaknesses that remain
after the cheaper ones were fixed:

- **Outbound traffic is open to any address** on ports 443, 80, 587 and 3306. Most malicious packages send
  what they steal with an ordinary HTTPS request, which the network policies allow.
- **Every application pod holds every credential.** The app, both workers, beat and the Jobs share the
  ServiceAccount ``smarter``, its IAM role, its Kubernetes Role (which includes Secrets), and one Secret with
  the database password, the Fernet key that encrypts Smarter Secrets, the LLM providers' API keys and the
  SES password (``helm/charts/smarter/templates/secret-env.yaml``, read with ``envFrom`` by every
  deployment).

Port 443 can't simply be closed, because several features call hosts that a manifest author or the LLM
chooses. All of them run **inside the chat request**, in the app's process:
``OpenAICompatibleChatProvider.process_tool_call()``
(``smarter.apps.backoffice.provider.services.text_completion.lib.openai_compatible_harness``) dispatches each
tool call in-process to:

- **API and SQL plugins**, and the web search and image search plugins (``smarter.apps.backoffice.llmtool.plugin``,
  ``smarter.apps.backoffice.connection``), which connect to any host, on 443, 80 or 3306;
- **MCP clients** (``smarter.apps.backoffice.mcpclient``), which connect to any MCP server;
- **Extensions** (``smarter.apps.backoffice.llmtool.extension``). An extension is third-party Python code: its archive
  is stored in the database, extracted and **imported into the app's own process** at run time
  (``extension/loader.py``), where it can read every credential. The registry's signature says who
  published an extension, not what its code does;
- **vector search**, which reaches the vectorstore's backend.

The LLM call itself also runs in the app's process, and an LLMClient or LLMHost can point it at a
custom endpoint.

The cloud and Kubernetes writes are already separate. They run in Celery tasks on the infrastructure
queue, in ``smarter-worker-infrastructure`` (:doc:`ADR-030 <030-task-queues>`), not in the app.

Decision
--------
Three parts, each useful by itself.

1. **A tool worker with no credentials.** Tool calls that reach hosts chosen by a manifest author or the
   LLM (API, SQL, web search and image search plugins, MCP clients, and extensions) run in a new
   deployment, ``smarter-worker-tools``, behind a boundary in code, ``ToolRunner``.

   - The app resolves everything a call needs before it sends it: the plugin's or MCP client's
     configuration, and the Smarter Secrets that call uses, decrypted. The message is a typed Pydantic
     model (:doc:`ADR-031 <031-pydantic-over-json>`), one per kind of tool.
   - The tool worker has no database access, no Fernet key, no LLM keys, no IAM role and no Kubernetes
     token (``automountServiceAccountToken: false``). It reaches Redis, to take calls and return results,
     and the internet.
   - The tool worker runs the same image. A malicious dependency runs there too, but finds nothing to
     steal except the one call's credentials, which the call was going to send to that host anyway.
   - The settings enforce it. In a worker without a database, the tool worker and the Extension worker,
     ``Settings.check_restricted_worker_credentials()`` refuses to start if the environment gives it any
     credential but its own Redis user's password and its own queue's tool-call keys. A credential is any ``SecretStr`` setting, so a new
     one is covered without being listed, and the exceptions are marked on their fields
     (:mod:`smarter.common.conf.credentials`). A deployment that passed the worker the platform's whole
     environment would fail at once, rather than run with every key in reach. docker-compose gives both
     workers only the settings that the Helm chart does, never ``.env``, so local development is isolated
     the same way. The check keys on ``SMARTER_DATABASE_UNAVAILABLE``, so a worker that lost that flag
     would skip it; each pod also names its kind in ``SERVICE_TYPE``, and a ``worker-tools`` or
     ``worker-extensions`` pod with a database refuses to start (``Settings.check_service_type()``). The
     settings' first log line names the kind and the checks made for it.
   - ``ToolRunner`` has two implementations: in-process (today's behavior, for local development and
     tests) and remote. A setting chooses between them, so the change can ship turned off.
   - Transport: a Celery task on its own queue, ``tools_celery_task_queue``, whose result the app
     waits for with a timeout (the tool's own timeout plus a margin). This follows ADR-030 and needs no
     new service. Waiting on a task's result is fine here, because the app's request waits, not a
     task. The cost is a Redis round trip per tool call, a few milliseconds beside a tool call's
     hundreds.

2. **Credentials by workload.** One ServiceAccount, IAM role and Secret per workload, each with only what
   it uses:

   ===================================== =========================================================
   Workload                              Credentials
   ===================================== =========================================================
   app (``smarter-api``)                 database, Redis, Fernet key, LLM keys, S3 (assets, data
                                         exports)
   ``smarter-worker``                    database, Redis, Fernet key, LLM keys, SES
   ``smarter-worker-infrastructure``     database, Redis, the IAM role for Route53, ACM and node
                                         groups, the Kubernetes Role (ingresses, certificates,
                                         Secrets)
   ``smarter-beat``                      database, Redis
   ``smarter-worker-tools``              Redis and its queue's tool-call keys; each call brings
                                         its own credentials
   Jobs (init, migrate)                  database (administrator), and what
                                         ``initialize_platform`` uses
   ===================================== =========================================================

   The table is a starting point. Phase 0 below checks it against the code: which settings each process
   reads, and which AWS and Kubernetes calls it makes.

3. **An egress allowlist for every pod but the tool worker.** The app, the workers, beat and the Jobs
   reach the internet only through an in-cluster egress proxy, which allows a list of hosts: the LLM
   providers, AWS's endpoints, and GitHub (``load_from_github``). Their network policy allows egress to the proxy, the database, Redis, Loki and DNS, and nothing else.
   The tool worker keeps today's rules: 443, 80, 3306 and DNS.

   - The proxy is `Smokescreen <https://github.com/stripe/smokescreen>`__, an HTTP CONNECT proxy built
     for this. It allows hosts by name, per client, and refuses private and metadata addresses, so it
     can't be used to reach the cluster's own services. ``HTTPS_PROXY`` and ``NO_PROXY`` in each pod's
     environment send requests, httpx (the OpenAI SDK), boto3 and urllib through it.
   - An LLMClient or LLMHost with a custom endpoint is a host that a manifest author chooses. Either its
     calls go through the tool worker too, or applying the manifest adds its host to the allowlist. The
     first is simpler; the second keeps one path for every LLM call.
   - Email: SMTP on 587 doesn't go through an HTTP proxy. Either sending moves to SES's HTTPS api
     (``django-ses``) and port 587 closes, or 587 stays open to SES's SMTP endpoint only.

Alternatives considered
-----------------------
- **DNS-aware network policies** (Calico Enterprise, Cilium) allow egress by host name in the CNI. They
  need a commercial Calico, or replacing the CNI on a running cluster. The proxy needs neither.
- **AWS Network Firewall** with domain lists filters at the VPC, so it can't tell the tool worker from the
  app: the pods' addresses change. It also costs about 0.40 USD an hour per Availability Zone, plus traffic.
- **A separate service** (an internal HTTP api) instead of a Celery queue for the tool worker. It avoids
  the result backend, but adds a server, its own scaling, and a second way for pods to talk to each
  other. Revisit if the Celery round trip proves too slow.
- **A separate image** for the tool worker with fewer packages. Worth doing later. It shrinks what a
  compromise can do there, but the tool worker already has nothing to steal.

Consequences
------------
What this stops, and what it doesn't:

- **A generic stealer in any dependency**, the common case, runs in every pod. In the tool worker it finds
  no credentials. In every other pod it finds credentials, but its HTTPS request to its own server is
  refused by the proxy.
- **An extension** runs only in the tool worker, with only its call's arguments.
- **A targeted attack is still possible.** Code running in the app can ask the tool worker to fetch a URL
  of its choosing, because fetching chosen URLs is what API plugins and web search do. That channel
  needs an attacker who knows Smarter's task protocol. It doesn't stop a determined, Smarter-specific
  attacker, and the proxy's log of every host contacted is what would show one. DNS lookups remain a
  second, slower way out for any pod.
- Tool calls gain a Redis round trip, and the tool worker is a deployment to scale and watch.
- Local development keeps the in-process runner, so ``make run`` and the tests don't need the proxy or
  the tool worker.

Plan
----
Phase 0, inventory
   For each process, which settings it reads, which AWS and Kubernetes calls it makes, and which hosts it
   contacts, from the code and from a week of the proxy in log-only mode (phase 4's proxy, allowing
   everything). The table in part 2 is corrected from this.

   The code's half is done, as of 0.48.8. It was read, not traced, so the proxy's log confirms it and
   finds what a search of the code misses: a host built at run time, or a library's own calls. What it
   found:

   .. image:: ../_static/adr-038/credentials.svg
      :alt: A matrix of the platform's credentials against its workloads, as of 0.48.8, before phase 3
            removed what each pod held but didn't use. The LLM providers' and services'
            keys, the MariaDB root password and the administrator's password are used only by the init Job
            (and the root password by the bastion), but every pod but the tool worker holds them. Every
            process with a database holds DJANGO_SECRET_KEY only because a startup check requires it. The
            app uses the SMTP password, the Kubernetes Role and the IAM role. The tool worker holds none.

   **Where each credential is read.** Everything is in one Secret, ``secret-env.yaml``, which the app,
   both workers, beat and the Jobs read with ``envFrom``. The bastion reads only the database's and
   AWS's keys, one by one, and has no ServiceAccount token. The backup CronJob has its own
   ServiceAccount and IAM role. The code reads each credential in these places:

   - **The LLM providers' keys** (OpenAI, Anthropic, Gemini, Mistral, Cohere, Fireworks, Together AI,
     Llama), the Google service account, Google Maps', Tavily's, Brave Search's and Pinecone's keys:
     only ``initialize_platform``'s commands read them from the environment (``initialize_providers``,
     ``initialize_llmtool_api_keys``, ``initialize_vectorstore_providers``), and each stores them as a
     Smarter Secret. Every other process reads them from the database, decrypted with the Fernet key.
     The app and the workers need the Fernet key, then, but not these keys: only the init Job does.
   - **The Fernet key** (``apps/core/secret/models.py``): every process that decrypts a Smarter Secret.
     That includes ``smarter-worker-infrastructure``, which part 2 leaves out: ``deploy_vectorstore``
     writes a self-hosted vectorstore's api key into a Kubernetes Secret.
   - **The database's password**: every process but the tool worker. ``require_django_secret_key()``
     makes every process with a database refuse to start without ``DJANGO_SECRET_KEY``, outside the
     local environment, so beat and the workers hold it too, though they sign nothing. Phase 3 has to
     relax that check for them.
   - **The MariaDB root password**: ``load_from_github``, for a repository's SQL scripts
     (``repository_scripts.py``), so the init Job, and the bastion. No running pod uses it.
   - **The backup account's password**: the backup CronJob and the bastion.
   - **The platform administrator's password**: ``initialize_platform`` only.
   - **The SMTP (SES) password**: every process that sends email. That includes the app, which part 2
     leaves out: activation, password reset and account contacts' emails are sent inside the request.
     Also the worker (data exports, notifications) and the Jobs (``email_job_log``).
   - **The social sign-in keys** (Google, GitHub, LinkedIn): Django's settings, used by the app only.
   - **The GitHub token** (``GITHUB_TOKEN``): skill downloads (``skill_sources.py``), bug reports, and the indexing of
     The Smarter Project's repositories (``mcpserver.services.github``).
   - **The Slack bot's token**: ``infrastructure.slack``, for the Jobs' notifications. The Slack app
     token is read only by the separate Slack bot chart. ``DOCKERHUB_*`` is read by no Python.

   .. image:: ../_static/adr-038/cluster-writes.svg
      :alt: The LLMClient, LLMHost, vectorstore and LLMHostCompute brokers hand their writes to tasks on the
            infrastructure queue, which smarter-worker-infrastructure runs against the Kubernetes api, Route53,
            ACM and EKS, with the only Kubernetes Role that writes. The app's status pages and tools read the
            Kubernetes api with a read-only Role.

   **Where the Kubernetes and AWS calls are made.** Part 2 gives the cluster and the cloud to
   ``smarter-worker-infrastructure`` alone. The code calls them from the app as well:

   - **The cluster, written from the app's request**: an LLMHost's ``deploy``, ``undeploy`` and
     ``delete`` (``LLMHostService.launch()``, ``destroy()``, ``delete()``: Deployments, Services,
     Ingresses, Secrets), and a vectorstore's ``apply`` and ``delete`` (``backend.provision()`` and
     ``destroy()``: a StatefulSet, Service, Secret and volume). The LLMClients' ingresses, DNS records
     and certificates are already infrastructure tasks.
   - **EKS and Auto Scaling, written from the app's request**: an LLMHostCompute's ``deploy``
     (``ComputeProvisioner.reconcile()``) creates and scales its node group, and its ``delete`` (a
     ``pre_delete`` receiver) deletes it.
   - **The cluster, read by the app**: an LLMHost's observation and logs, a vectorstore's conditions
     and logs, the MCPServer's status tools (pods, nodes), ``smarter status``
     (``get_kubernetes_cluster_info()``), and the startup check ``check_kubernetes``, which the app and
     every Celery worker but the tool worker run.
   - **AWS, read by every process with a database**: ``sts:GetCallerIdentity`` when the settings are
     checked (``aws_credentials_work()``). Without AWS it only warns.
   - **S3**: the data exports (worker: ``put_object``, a presigned url, and ``delete_object`` when they
     expire), and the static files on the CDN (init Job, ``collectstatic``).
   - **The init Job** reads Route53 (``verify_dns_configuration``), rewrites the LLMClients' ingresses
     (``retarget_llmclient_ingresses``) and reads the cluster for the inventory
     (``sync_infrastructure_inventory``, which beat also schedules on the infrastructure queue).

   So the Kubernetes Role can't move to ``smarter-worker-infrastructure`` alone until the LLMHost,
   LLMHostCompute and vectorstore brokers hand their writes to infrastructure tasks, as the LLMClient's
   already do. Until then the app needs the write Role and the EKS permissions. Its reads need a
   read-only Role of their own either way.

   Those writes are now infrastructure tasks (issue #1080), so the app only reads the cluster. The
   LLMHost broker, the REST api, the admin's reconcile action and the compute's ``pre_delete`` receiver
   call :mod:`smarter.apps.backoffice.llmhost.tasks.queue`. Its functions check what can be checked with reads
   alone, e.g. budgets, the spec, Secrets and whether the cluster is reachable, record the queued change
   as the status message, and queue ``launch_llmhost``, ``destroy_llmhost``, ``delete_llmhost``,
   ``reconcile_llmhost_compute`` or ``delete_llmhost_nodegroup``. The vectorstore broker, its REST api
   and the console's delete call :mod:`smarter.apps.backoffice.vectorstore.tasks.queue`'s
   ``queue_provision_vectorstore()``, ``queue_undeploy_vectorstore()``, ``queue_delete_vectorstore()`` and
   ``queue_deploy_vectorstore()``, which queue ``provision_vectorstore``, ``undeploy_vectorstore``,
   ``delete_vectorstore`` and ``deploy_vectorstore`` (:doc:`ADR-030 <030-task-queues>`, rule 10).

   .. image:: ../_static/adr-038/egress.svg
      :alt: For each process, the services in the cluster it reaches, the fixed hosts on the internet,
            which seed phase 4's allowlist, and the hosts that a manifest author chooses. Custom Providers'
            endpoints and pages (#1085), MCPClient catalogs and vectorstores (#1081) go through the tool
            worker; the default worker still reaches the LLM prices' pages. The tool worker reaches every
            host a tool call chooses.

   **Which hosts each process contacts.** The fixed hosts, the seed of phase 4's allowlist:

   - App: the LLM providers' apis, Pinecone's, the social sign-in providers', GitHub's
     (``api.github.com``, ``raw.githubusercontent.com``, ``codeload.github.com``; ``smarter version``
     fetches the cli's ``VERSION`` file), the account manager's subscription api
     (``api.am.<root domain>``), SES's SMTP endpoint, and AWS's STS and S3. In-cluster: MariaDB,
     Redis, Loki, the Kubernetes api, the LLMHosts and the self-hosted vectorstores.
   - ``smarter-worker``: the LLM providers (prompts, embeddings, the LLM price checker), Pinecone,
     GitHub and the blog (indexing), the extension registry (``smarter-sh.github.io``), SES and S3.
   - ``smarter-worker-infrastructure``: Route53, ACM, EKS, the Kubernetes api, and public DNS
     (``resolve_domain()``).
   - beat: Redis (RedBeat), and STS when the settings are checked. It only sends tasks.
   - Jobs: all of the above, and GitHub's clones (``load_from_github``), the extension registry
     (``install_official_extensions``) and Slack's api.

   And the hosts that a manifest author chooses, reached outside the tool worker. These decide phase
   4's custom-endpoint question for more than LLMs:

   - **An MCPClient's catalog.** Each tool call goes through the runner, but the connection that
     lists the server's tools (``mcpclient.caching.connect()``) is made in the app, when a chat builds
     its tools and when the console refreshes it, and in the worker (``mcpclient.tasks``), with the
     MCPClient's credential. It now goes through the runner, as an MCP call whose operation is
     ``discover`` (#1081), and so does the MCPClient api's own tool call view, which the inventory
     missed: ``mcpclient.execution.run_mcp_call()`` sends every MCP operation.
   - **A vectorstore's ApiConnection**, e.g. Qdrant Cloud: the app (search) and the worker (loading
     documents). A managed Qdrant's url is its owner's ApiConnection's, any url, which the vendor's
     client reached from those pods with no check of its address: a manifest could point them at the
     cluster's private network. Every operation of a managed database now goes through the runner, as
     the ``vectorstore`` kind (#1081), with the vectors embedded in the app, and the executor refuses a
     private address; the tool worker's network policy opens Qdrant Cloud's port, 6333.
   - **A custom Provider's endpoint**, as part 3 says. An LLMClient has no endpoint of its own: it
     names a Provider, whose ``base_url`` a superuser may set to any host, and a Proxy, which any account
     may apply, may name a base url of its own. The app, and the
     worker that verifies models, called it with the OpenAI SDK, LangChain and httpx, for chats,
     guardrails, embeddings, model checks and Proxies. Every one of those clients now uses
     ``smarter.apps.backoffice.provider.egress.ProviderTransport``, which calls a built-in Provider's host
     (``BUILTIN_PROVIDER_HOSTS``) or an LLMHost's from the process, and sends any other host through the
     runner, as an ``http`` call that carries the request's bytes and the Provider's key (#1085). An
     LLMHost's endpoint is in the cluster, which the tool worker can't reach; the platform created it.
     A response through the tool worker comes back whole, so a Proxy's stream arrives as one chunk.
   - **A provider's website, terms and docs urls** (``provider.verification``): the worker, now through
     the runner (#1085). An LLM price's ``source_url`` (``llm_price_checker``): still the worker.
   - ``PluginDataApi.execute_request()`` still calls ``requests.get()`` itself, outside the runner.
     Nothing calls it, or the ``test()`` and ``sanitized_return_data()`` that wrap it, so they can be
     deleted. ``smarter.apps.backoffice.api.utils.apply_manifest()``, which posts a manifest to the platform's
     own url, has no caller either. Both are gone (#1082): the platform's test fixtures used that
     ``apply_manifest()``, and now apply with the broker, in process, as its ``apply_manifest_v2()``
     did, which took its name.

Phase 1, the boundary (smarter)
   ``ToolRunner``, its call and result models, and the in-process runner, with every tool call in
   ``process_tool_call()`` going through it. No change in behavior. Tests: each kind of tool, through
   the runner.

   In progress. The runner is :mod:`smarter.apps.backoffice.llmtool.runner`: ``ToolCall`` and
   ``ToolCallResult``, the ``InProcessToolRunner``, and ``TOOL_EXECUTORS``, which maps each
   kind of call to its executor by dotted path, so that ``llmtool`` imports none of the apps it runs
   tools for. Caching stays in the app, around the runner: a call is resolved, and its credentials
   read, only when the cache misses. MCP clients go through it: the toolkit resolves an
   ``MCPToolCall``, which carries the MCPClient's ``MCPEndpoint`` (its url, transport, timeout,
   headers with the credential, and its permissions), and ``execute_mcp_call()`` connects from the
   endpoint alone, checking the permissions again. API plugins go through it too:
   ``ApiConnection.execute_query()`` resolves an ``ApiToolCall`` (the full url, and the headers with
   the connection's ``Authorization``), ``execute_api_call()`` sends it with ``safe_http``, and the
   app sends the connection's signals from the result, whose ``status_code`` tells a rejected
   credential from other failures. So do the web search apis (Brave, Tavily), the Brave image search
   and its checks of each image's url, as the generic ``http`` kind: ``fetch_with_runner()`` takes the
   place of ``safe_http.fetch()``, sends an ``HttpToolCall`` with ``fetch``'s arguments, and turns the
   result back into a ``SafeResponse``, with the body in base64. Every website's robots.txt is an
   ``http`` call too. The web search plugin's fetch of a page is the ``webfetch`` kind: its
   ``redirect_policy``, a function, travels as data (the domain policy's allowed and blocked domains,
   and whether to obey robots.txt), and ``execute_webfetch_call()`` builds the function where the call
   runs. SQL plugins are the ``sql`` kind: ``SqlConnection.execute_query()`` resolves a ``SqlToolCall``
   (the database's settings with its password, the final SQL, and the SSH tunnel's settings for
   ``tcpip_ssh``), and ``execute_sql_call()`` opens the tunnel, connects, queries and closes both. A
   failure to connect is a ``failure``, and a query the database rejects is ``is_error``, so the app can
   still tell them apart. The SSH tunnel, which was broken, now works, and pins the SSH server's host key
   to ``sshKnownHosts`` instead of writing an unknown key to the database mid-connection, which a worker
   couldn't do. Extensions are the ``extension`` kind: ``ExtensionToolCall`` carries the LLM's
   arguments, which the Extension's own model checks where the tool runs, the settings with their secrets decrypted, the Extension's switches, read from waffle in
   the app, and who called, as plain identifiers (``ExtensionCaller``: account number, user id,
   LLMClient name), which replace the ``account``, ``user_profile`` and ``llmclient`` database objects
   that an Extension's context used to hold. ``execute_extension_call()`` runs the tool in its thread,
   with its timeout.

   Done: every tool call that reaches a host chosen by a manifest author or the LLM goes through the
   runner. Vector search, static and skill plugins stay in the app: they reach no such host. One
   dependency on the database remained for phase 2: an Extension's code, its archive, which a process
   read from the database the first time it ran a version (``load_by_key()``).

Phase 2, the tool worker (smarter, Helm chart)
   The remote runner, the ``tools`` queue, ``deployment-worker-tools.yaml`` with its own ServiceAccount, no
   Secret and no token, and its network policy (smarter-infrastructure). Behind a setting, off by
   default, and turned on in prod once the suite passes with the remote runner.

   Built, and off by default in the chart. smarter-sh's deploy action, ``.github/actions/deploy``, turns
   it on with its input ``tool-worker-enabled``, ``true`` by default. ``RemoteToolRunner`` sends each call, as JSON, in the Celery task
   ``run_tool_call`` on the queue ``tools_celery_task_queue``, and waits for its result in the result
   backend, the broker's Redis. ``CELERY_TASK_IGNORE_RESULT`` keeps every other task's result out of it,
   and a result is forgotten once read. ``TOOL_CALL_MODELS`` maps each kind to its call's model, which
   rebuilds the call in the worker. ``SMARTER_APP_LLMTOOL_TOOL_RUNNER`` (``in_process`` or ``remote``)
   chooses the runner. Inside the worker, every call runs in process, so that an executor's own calls,
   such as a page fetch's robots.txt, don't go back to the queue. A worker that doesn't answer within
   four times the call's timeout, plus 15 seconds, is a ``failure`` for the LLM, as is a task that fails.

   The worker, ``smarter-worker-tools``, sets ``SMARTER_DATABASE_UNAVAILABLE``: it opens no database
   connection, reads every waffle switch as off (Extensions get theirs in the call), and runs without
   the Django secret key, which would let code there forge the platform's sessions. Its Celery app
   registers ``run_tool_call`` and Celery's own tasks only, so a message for any other task that lands
   on its queue is rejected, not run. Each call it runs is logged on one line, labeled with the tool,
   the LLMClient, the chat session (masked) and the request, never its arguments or result. An Extension's
   archive reaches it through the cache: the app publishes the archive, keyed by its sha256, when it
   resolves a call for the remote runner, and renews it on each call; the worker checks the sha256
   before it loads the code. The chart's ``workerTools`` deploys it with a Secret of its own, holding
   the broker's and the cache's url and settings that aren't secret, a ServiceAccount without a token or
   an IAM role, ``AWS_EC2_METADATA_DISABLED``, and pods in the application-group ``smarter-tools``, to
   which none of the platform's network policies apply. Its own policy lets it reach Redis, MariaDB's
   port, DNS, and the internet on 443, 80 and 3306, but no private or link-local address: not the app,
   the other pods, the EKS api or the instance metadata service.

   The call's arguments, with its credentials, wait in Redis until the worker takes the task. So the
   app encrypts each call with a Fernet key of its own, and stores that key in Redis, encrypted with a
   Fernet key of the queue's, for as long as the app waits (issues #1293, #1304). The task carries only
   the encrypted call and its id. The worker claims the call's key with ``GETDEL``, which removes it,
   and encrypts the call's result with it, so that only the app, which kept the key, reads the result.
   The tools queue and the Extensions queue each have their own key,
   ``SMARTER_APP_LLMTOOL_TOOL_CALL_ENCRYPTION_KEYS`` and ``SMARTER_APP_LLMTOOL_EXTENSION_CALL_ENCRYPTION_KEYS``.
   The app and the platform's workers hold both. Each restricted worker holds only its own, and refuses to
   start without it. A copy of Redis's data, or a pod that can read Redis but holds neither key, sees
   only the task's name, the kind of call and its label. Neither key protects data at rest: a call
   lives in Redis for seconds, so a new key fails only the calls in flight, and the setting takes the
   new key and the old one, separated by a comma, for a rotation without even that.
   smarter-infrastructure generates both keys, once per installation. MariaDB's port stays open to the worker for SQL plugins whose connection is the platform's
   own MariaDB, such as Stackademy's; the worker has no credential for it but the call's. Code running
   in the tool worker, an Extension's included, held the broker's and the cache's Redis url, so it could
   reach the cache, the sessions and the other workers' queues. The tool worker is now Redis's ``tools``
   user, which reaches only its own queue, its results and a few cache keys (ADR-030, rule 8).
   Extensions' calls, the third-party code, run apart, in the Extension worker,
   ``smarter-worker-extensions`` (#1077): on their own queue, each call in a process of its own
   (``--max-tasks-per-child=1``), and as the Redis user ``extensions``, which can't read the tools queue.

   A worker holds its queue's key, so code that takes it over could once read every call waiting on that
   queue. Now each call waiting there is sealed with a key of its own, which the worker's Redis user may
   only claim: its ACL grants ``GETDEL`` on ``tool_call_key:<its queue>:*`` and no other command on those
   keys, and it can't list keys. Code that claims another call's key reads that call, but the call then
   fails in its worker, which finds the key gone, and the worker and the app both log a WARNING with
   the call's id. Stealing a call therefore breaks it rather than reading it quietly. An Extension lives
   for its own call alone, so it would have to guess another call's id, a random UUID, while that call
   waits. What remains is that race, which a stolen call always shows in the log.

   Running the calls in the worker was not enough, because the app still imported each Extension to read its
   tools' definitions, and ran its lifecycle hooks, with every credential in reach. The app no longer does
   either. The ``extension_inspection`` kind has the Extension worker import the code and return the
   definitions, which the app checks and saves with the installed version, and the hooks are gone. An
   Extension's manifests, which are applied as the platform's administrator, may create only plugins,
   connections and Secrets, refer only to those that it ships, and never change another resource. Where
   there is no worker, only Official Extensions run, in the app.

Phase 3, credentials by workload (Helm chart, smarter-infrastructure)
   A ServiceAccount, IAM role and Secret per workload, from the phase 0 table. The Kubernetes Role
   moves to ``smarter-worker-infrastructure`` only, and the app keeps a read-only Role that leaves out
   Secrets: today's shared Role lets every pod that has it read every Secret in the namespace.

   It is done in four steps, each shipped on its own. First, each credential setting says which kinds of
   pod hold it, with ``HeldBy`` (:mod:`smarter.common.conf.credentials`), and ``make chart-credentials``
   writes that for the chart (``files/credentials.json``). A pod that holds a credential its kind doesn't
   use logs it, by name, and starts; a later release refuses it, as the tool worker already is. Then each
   pod's Secret is built from that map, then each gets its ServiceAccount and Role, and smarter-infrastructure
   its IAM roles.

   Each kind of pod reads its own Secret, ``<appName>-env-<pod>`` (``templates/secret-env.yaml``), which
   ``smarter.podEnv`` builds from the chart's ``env`` without the credentials that the map doesn't give that
   kind; the shared ``<appName>-env`` is gone. Celery Beat and the migrate Job hold only the database's and
   Redis's passwords, and only the init Job, the backup Job and the bastion the database administrator's.
   Each pod's ``checksum/env`` is its own Secret's, so a changed credential rolls only the pods that hold it.
   Making the map complete took a kind of pod and two settings. The backup CronJob is ``job-backup``: it
   dumps the database, saves the dump to S3 and emails and posts its result, so it holds the administrator's
   and the backup account's passwords, AWS's keys, SMTP's and the Slack bot token. The backup account's
   password and the Slack bot's app token, which only the chart's scripts and the Slack bot use, are
   credential settings now, so that the map says who holds them; the app token, ``HeldBy()``, reaches only
   the Slack bot, from a Secret of its own, ``<appName>-env-slack-bot``.

   The map filters credentials only, so the other settings still reached every kind (#1103). The Docker Hub
   account, which only the chart's image-pull Secret needs, was in every pod's environment; ``smarter.env``
   now leaves it out. And the kinds that read few settings get those alone (``smarter.podKeys``): the
   bastion the four keys its pod spec names, the backup Job, the migrate Job and Celery Beat what their
   commands read and what Django's prod settings need to start. Each list was found by running the kind's
   command, from the image, with nothing else, and a render test pins it. The app and both workers read
   most settings, and keep every one but the credentials they don't hold.

   Each kind of pod also runs as its own ServiceAccount, ``<appName>-<pod>``, whose Role and ClusterRole allow
   only what an inventory of every Kubernetes call found its code does (``templates/rbac.yaml``). Every cluster
   write is ``smarter-worker-infrastructure``'s, which alone may read a Secret. The app only reads: pods, their
   logs, events and metrics, Deployments, StatefulSets and volumes, and no Secret; the web console's superuser
   terminal runs a shell with its token, so it can do no more. The init Job may write only the LLMClient
   Ingresses that ``initialize_platform`` retargets; ``smarter-worker`` reads only its namespace, when it starts;
   Celery Beat, the migrate Job and the backup mount no token. The inventory found one write left in the app: a
   vectorstore's status view took a stalled deploy over, and created its cluster resources, in the request. It
   now leaves that to Beat's check, on the infrastructure worker (``VectorstoreService.reconcile(take_over=...)``).
   Step 4 gives each of them its own IAM role, ``<namespace>-smarter-<pod>-irsa``, trusted by that
   ServiceAccount only, from a second inventory, of every AWS call. Every Route53, ACM and node group change
   is ``smarter-worker-infrastructure``'s; the init Job also writes the platform's own DNS records
   (``verify_dns_configuration``). The app reads the cluster's status and uses the environment's bucket
   (profile images, Provider logos, static files); the worker uses only the data exports bucket. Celery Beat
   and the migrate Job make no AWS call: they have no role, ``AWS_EC2_METADATA_DISABLED`` keeps boto3 from
   asking the node for one, and the settings don't ask STS for credentials they don't use
   (``Settings.uses_aws``, from ``SmarterPodCapabilities.aws``). Five actions that nothing called left the policy: Route53
   ``DeleteHostedZone``, ``GetChange`` and ``ListHostedZonesByName``, ACM ``DeleteCertificate`` and EC2
   ``DescribeRegions``. The deploy action derives each role's ARN from the shared one's, by
   smarter-infrastructure's naming, so no secret was added. The backup's role may now save a log too large
   to email, which it couldn't before.

   A credential that has a Smarter Secret has the Secret as its only source. The 14 keys that the init Job
   stores as Secrets (the built-in Providers', Google's, the search services' and the managed vector
   databases') have no setting and no environment variable (issue #1099). The chart's ``bootstrapSecrets``
   values become the Kubernetes Secret ``smarter-bootstrap-secrets``, which only the init Job mounts, as
   files, at ``smarter_settings.bootstrap_secrets_dir``. ``manage.py initialize_bootstrap_secrets`` turns
   each file into the Smarter admin's Secret of the file's name, and every service reads the Secret. Google
   Maps' key has no fallback when its Secret is missing, and a Provider without a key says which Secret to
   set.

   Checking each credential's readers corrected phase 0 twice. ``smarter-worker-infrastructure`` sends email
   (a custom domain's verification result), so it holds the SMTP credentials. Both workers sign what the
   app verifies: an account contact's email carries an unsubscribe token signed with ``SECRET_KEY``. So
   ``require_django_secret_key()`` still requires the key in the app, both workers and the init Job, and no
   longer in Celery Beat and the migrate Job, which sign nothing. The Stripe keys are read by nothing, and
   held by no pod.

Phase 4, the egress proxy (Helm chart, smarter-infrastructure)
   Smokescreen in the namespace, in log-only mode, then enforcing, and the network policies of every pod
   but the tool worker narrowed to the proxy. The decisions on custom LLM endpoints and email are made
   before this phase.

   Stage 1 is in the chart: ``egressProxy`` in ``values.yaml``, off by default, deploys Smokescreen
   (``ghcr.io/stripe/smokescreen``, pinned by digest) with an ACL whose default rule reports: it allows
   every host and logs the ones its allowlist doesn't list, with ``enforce_would_deny``. The allowlist is
   seeded with the fixed hosts above. The pods present no client certificate, so every request gets the
   default rule (``allow_missing_role``), and the log tells the pods apart by their addresses. The app,
   both Django workers, Beat and the Jobs get ``HTTPS_PROXY``, ``HTTP_PROXY`` and ``NO_PROXY``; the tool
   worker, the Extension worker and the bastion don't. Smokescreen refuses private addresses whatever the
   action, so ``NO_PROXY`` sends the cluster's services, its api and the metadata service around it.
   :doc:`/smarter-framework/smarter-on-kubernetes/egress-proxy` describes it.

   The way around the proxy closes with ``close_direct_egress`` in smarter-infrastructure, which removes
   the internet rules from the platform's pods' network policy. It doesn't depend on stage 2. A
   SqlConnection's connection test runs in the tool worker, like its queries, so that nothing in the app
   connects to an outside database.

   Stage 2 enforces one allowlist, which every proxied pod shares. Decided after nine days of stage 1's
   log (17,796 decisions, December 2026): every host that the platform needs is on the list, so
   enforcing it now stops a stolen credential's way out to any other host. The lists do differ:
   ``smarter-worker-infrastructure`` contacts only AWS's endpoints, while the app also calls the LLM
   providers. An allowlist per workload would therefore narrow it further, but Smokescreen tells its
   clients apart only by their TLS client certificates, so either the pods present one, or each kind of
   pod gets a proxy of its own. That is a later step, and enforcing doesn't wait for it.

Decisions for the maintainers
-----------------------------
1. Custom LLM endpoints: through the tool worker, or added to the allowlist when a manifest is applied.
   Decided: through the tool worker. An LLMClient's or LLMHost's custom endpoint is a host that a manifest
   author chooses, like every other one that #1081 moved behind the runner, so the app's allowlist stays
   fixed: the built-in providers only. Implemented (#1085): a Provider's ``base_url`` is the endpoint, and
   ``smarter.apps.backoffice.provider.egress`` decides for each request, as phase 0 describes. An LLMHost's
   in-cluster endpoint stays in the app.
2. Email: SES's HTTPS api, closing 587, or 587 to SES only. Decided: SES's HTTPS api, through the proxy,
   with the pods' IAM roles; port 587 closes, and the SMTP user's password goes. Implemented (#1085):
   ``SMARTER_SUBSYSTEM_EMAIL_BACKEND: ses``, which the Helm chart sets, sends with
   :class:`~smarter.apps.core.infrastructure.providers.aws.email.SESEmailService`; SMTP stays the default
   off AWS.
3. Whether phase 2 ships before phase 3. Decided: it did, because the tool worker contains extensions,
   the larger risk, and doesn't depend on the credential split.
