The Tool Worker
===============

The tool worker, ``smarter-worker-tools``, is the Celery worker that executes LLM tool calls: API, SQL
and MCP calls, and the web search plugin's searches and page fetches. Extensions' tools run in a worker
of their own, the Extension worker, ``smarter-worker-extensions`` (below). These run requests and code
that manifest authors, Extension authors and the LLM choose, so both hold nothing else of the platform's: no database, no Smarter Secret, no Django or Fernet key, no LLM
provider's key, no IAM role and no Kubernetes token. Each call brings the credentials that it needs,
resolved by the app. :doc:`ADR-038 </adr/038-tool-isolation-and-egress>` is the design, and
:doc:`/smarter-resources/llmtool/runner` describes the runner that sends calls to it.

The tool worker also knows only its own task, ``run_tool_call``. It runs the platform's image and
Celery app, which register every app's tasks, so at startup it removes all but that one and Celery's
own from its registry (``TOOL_WORKER_TASKS`` in :mod:`smarter.lib.celery_conf`). Its banner lists
that one task, and it rejects any other message on its queue as an unregistered task.

Without the tool worker, which is the default, the app runs each tool call in its own process, where
the platform's credentials are.

The Extension Worker
--------------------

An Extension is third-party Python code, which the worker imports and runs. In the tool worker, it would
share its processes and its Redis user with every other kind of tool call, and could see their credentials:
code that an Extension runs at import stays in its process for every later call there, and the tools queue,
which the tool worker must read, holds every waiting call with its credentials. So Extensions' calls run
apart, in the Extension worker, ``smarter-worker-extensions`` (issue #1077):

- the app sends each Extension's call to its own queue, ``extensions_celery_task_queue``
  (``SMARTER_APP_EXTENSIONS_TASKS_CELERY_TASK_QUEUE``), and every other kind to ``tools_celery_task_queue``
  (``queue_for_kind`` in :mod:`smarter.apps.backoffice.llmtool.runner`);
- each call runs in a process of its own (``--max-tasks-per-child=1``), forked from the worker's loaded
  parent and discarded after the call, so nothing an Extension leaves behind reaches a later call;
- its Redis user is ``extensions``, which reaches only its own queue, the results and Extensions' archives:
  not the tools queue, where API, SQL and MCP calls wait;
- it also imports an Extension when an administrator installs it, to list its tools for the app, which saves
  them and so never imports the code itself (:mod:`smarter.apps.backoffice.llmtool.extension.inspection`);
- each worker refuses a call of the other's kind, which only something other than the app could have put on
  its queue, e.g. an Extension that pushes an API call onto the Extensions queue.

Otherwise it is the tool worker: the same image, no database, its own Secret (``smarter-env-extensions``),
the ServiceAccount ``smarter-tools`` without a token or an IAM role, and pods in the application-group
``smarter-tools``, so that the same network policies apply. The chart deploys it with the tool worker,
sized by ``workerTools.extensions``. The other Extensions' calls waiting on its own queue are each
sealed with a key of their own, which its Redis user can only claim once, so taking one breaks that
call, and the log shows it. Results are encrypted with their call's key, which it doesn't have.

What the Chart Deploys
----------------------

``workerTools.enabled`` adds:

- the Deployment ``smarter-worker-tools``, ``global.replicaCount`` pods (1 by default, see
  :doc:`/smarter-platform/system-administration/operations`), each
  running ``workerTools.concurrency`` calls at once (4 by default), in threads of one process with
  ``workerTools.pool: threads``, the default, or each in a process of its own with ``prefork`` (see
  :doc:`/smarter-platform/system-administration/operations`), on the queue
  ``SMARTER_APP_TOOLS_TASKS_CELERY_TASK_QUEUE``. It runs without task events (no ``-E``), which would
  copy each call's arguments to Celery's events stream, and without the init container that waits for
  the database;
- its Secret, ``smarter-env-tools``, with only its own Redis user's credentials, its queue's tool-call
  keys, settings that aren't secret, ``SMARTER_DATABASE_UNAVAILABLE=true`` and
  ``AWS_EC2_METADATA_DISABLED=true``. The template ``smarter.toolWorkerEnv`` in ``_helpers.tpl`` lists
  them. The worker refuses to start if its environment gives it any other credential, e.g. a provider's
  API key, the Fernet key or the other worker's tool-call keys: every ``SecretStr`` setting but its own
  Redis password and its own keys (``Settings.check_restricted_worker_credentials()``, and
  :mod:`smarter.common.conf.credentials`). It refuses to start without its keys, too. The error names the
  settings, never their values;
- its Redis user, ``tools`` (``redis.master.preExecCmds``), described below;
- its ServiceAccount, ``smarter-tools``, which has no IAM role and no Kubernetes permissions, and whose
  token isn't mounted.

It also sets ``SMARTER_APP_LLMTOOL_TOOL_RUNNER=remote`` in the platform's environment, so that the app
and the other workers send their tool calls to the tool worker, unless ``env`` sets it.

The tool worker's pods are in the application-group ``smarter-tools``, not ``smarter``, so that none of
the platform's network policies apply to them. smarter-infrastructure's ``smarter-tools-egress`` lets
them reach Redis, MariaDB's port, for SQL plugins whose connection is the platform's own database, DNS,
and the internet on ports 443, 80 and 3306, but no private or link-local address: not the app's pods,
the other workers, the nodes, the EKS api or the instance metadata service. Redis's and MariaDB's own
policies admit them. Nothing may connect to the tool worker.

Its Redis User
--------------

Every other pod is Redis's ``default`` user, which may do anything. The Extension worker is the user
``extensions``, with the rules below for its own queue and its own ``@cache_results`` keys,
``extensions_cache:*``. The tool worker is
the user ``tools``,
whose password smarter-infrastructure generates in the Secret ``smarter-redis-users``, and whose ACL lets
it touch only:

- its own queue, ``tools_celery_task_queue``, and the keys under that name where kombu keeps its messages
  in flight (``CELERY_BROKER_TRANSPORT_OPTIONS`` in ``settings/base/celery.py``);
- the tool calls' results, ``celery-task-meta-*``;
- Extensions' archives in the cache, read-only;
- its own ``@cache_results`` keys, ``tools_cache:*``, e.g. the robots.txt rules that a page fetch checks.
  The Helm chart (``smarter.toolWorkerEnv``) and docker-compose give each of the two workers the
  cache-results package's ``CACHE_RESULTS_CACHE``: the cache's database, as the worker's own user, under
  the key prefix ``<user>_cache``. Every other pod leaves it unset, and caches results in the platform's
  cache;
- the console's log streams, write-only.

It may not list keys or channels, whose names include sessions' keys, nor subscribe to a channel. So code
that a tool call runs there, an Extension's included, can't push a task to another worker's queue, such as
the infrastructure worker's, which holds the Kubernetes Role and the IAM role, nor read anyone's session
or edit Celery Beat's schedule (:doc:`ADR-030 </adr/030-task-queues>`, rule 8). For the same reason, the
tool worker doesn't declare its queue, which would write kombu's routing set (the app declares it), and
runs without remote control, mingle, gossip or heartbeats.

When it starts, the tool worker checks this itself (``check_tool_worker_redis`` in
:mod:`smarter.apps.core.infrastructure.startup`): it reads its own queue, then tries each read that its user
must be refused, and logs one line per read, INFO when it is refused and ERROR when it isn't. The ACL's
rules are in the Helm chart's ``values.yaml``; docker-compose's Redis has the same, which a test keeps
in step. ``make redis-chart-check`` starts the chart's Redis the way its pod does, from the rendered
chart and the image it pins, and checks what ``tools`` may and may not do: run it after any change to
Redis's values or its image.

The tool worker's liveness probe looks for its process (``pgrep``), not, as the other workers' does, for an
answer to a ping: a ping goes through remote control, which the tool worker doesn't take, and its Redis
user can't reach.

Turning It On
-------------

1. Apply smarter-infrastructure's network policies for ``smarter-tools`` in the environment, and its
   Secrets ``smarter-redis-password``, ``smarter-redis-users`` (with its keys ``tools`` and
   ``extensions``), ``smarter-tool-call-encryption-keys`` and ``smarter-extension-call-encryption-keys``.
   Without the policies, the namespace's
   default-deny policy keeps the tool worker from reaching Redis: it starts, but takes no task, and every
   tool call fails after its timeout. Without ``smarter-redis-users``, the tool worker has no Redis
   password, and refuses to start. Without its encryption keys' Secret, it refuses to start too.
2. Set ``workerTools.enabled: true`` in the environment's values, and deploy. smarter-sh's own deploy
   action, ``.github/actions/deploy``, sets it from its input ``tool-worker-enabled``, ``true`` by default.
3. Watch a tool call: its ``run_tool_call`` task appears in ``smarter-worker-tools``' log, and the
   tool's answer in the chat. ``smarter-worker-tools`` is a component of the MCPServer's log tools.

To turn it off, set ``workerTools.enabled: false`` and deploy: the app runs tool calls itself again.

What Changes for Tool Calls
---------------------------

- **Latency.** Each call makes a round trip through Redis, a few milliseconds.
- **Timeouts.** The app waits four times the call's own timeout, plus 15 seconds, at most 10 minutes.
  A tool worker that doesn't answer in that time, e.g. because none is running, is an error that the
  LLM sees and can recover from, not a failed prompt.
- **Waffle switches** read as off in the tool worker, which has no database. Extensions receive their
  switches with each call, read in the app.
- **Extensions' code** reaches the tool worker through the cache: the app publishes an installed
  version's archive there, keyed by its sha256, when it installs it or sends a call, and the tool worker checks the
  sha256 before it loads the code. An archive that isn't in the cache, e.g. right after
  ``manage.py reset_cache``, is published again by the next call.
- **The log.** The tool worker logs one line per call: its kind, its task id, its outcome
  (``succeeded``, ``tool error`` or ``failed``, with the HTTP status when there was a response), how
  long it took, and its label: the tool's name, the LLMClient, the chat session's key, masked, and the
  request's id. For example, ``http call 8b96acda-... succeeded (HTTP 200) in 0.586s: tool=image_search
  llmclient=stackademy (12) session=****a1b2c3 request=-``. A call that failed or that the tool answered
  with an error is a warning, unless the app already records its target as failing: the hourly refresh
  of an MCPClient whose server stays unreachable warns once, when it begins failing, and logs ``INFO``
  after that, labeled ``tool=<mcpclient>:catalog``. The line never holds the call's arguments, its result or a failure's text,
  which can hold a credential or what a database answered. Celery's own lines hide each task's
  arguments and result. A call made outside a chat, e.g. by an orchestration, is ``unlabeled``. When
  the tool worker doesn't answer, the app logs a warning with the same label.
- **Credentials in Redis.** A call's arguments, with its credentials, wait in Redis until the tool
  worker takes the task. Its result waits until the app reads it, then is deleted. Both are encrypted
  (issues #1293, #1304). The app encrypts each call with a Fernet key of its own, and stores that
  key in Redis, under ``tool_call_key:<queue>:<call id>``, encrypted with a Fernet key of its queue's,
  for as long as it waits for the call. The worker claims the key with ``GETDEL``, which removes it, and
  encrypts the result with it. In Redis, a message shows only the task's name, the kind of call, its
  label and its id. The tools queue and the Extensions queue have different keys, so neither worker
  can read the other's calls or results. Each worker's Redis user may only ``GETDEL`` its own queue's
  call keys, not read or list them, so code in a worker that claims another call's key breaks that
  call: its worker finds the key gone, answers with no result, and logs a WARNING with the call's id,
  as the app does.
- **Rotating a key.** A call lives in Redis for seconds, so a new key fails only the calls in flight
  while the pods restart. To lose none, put the new key first in the setting, then a comma and the
  old key: the first key encrypts, and every key decrypts. Remove the old key at the next deploy.

Local Development
-----------------

``make run`` starts ``smarter-worker-tools`` and ``smarter-worker-extensions`` too, with ``SMARTER_DATABASE_UNAVAILABLE=true``, as Redis's
``tools`` user, which docker-compose's Redis defines with the chart's rules. Like a deployment, neither
loads ``.env``: each gets only the non-secret settings that the chart gives it, from ``.env`` when it sets
them and otherwise each setting's own default (``x-restricted-worker-environment`` in both compose files),
its own Redis user, and its own tool-call keys, which ``make`` adds to ``.env`` when they are missing.
So they are isolated from your credentials locally too. It takes calls only
when ``.env`` sets ``SMARTER_APP_LLMTOOL_TOOL_RUNNER=remote``; the tests use the in-process runner.
