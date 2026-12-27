---
name: smarter-development
description: Start here for any change to the Smarter repository (Django backend, SAM resources, the web console's backend side, Sphinx docs, tests, commits). Gives the non-negotiable rules, the pattern-first workflow, and an index of the narrower smarter-* skills to load for each kind of work.
---

# Smarter Development

Smarter is a Django platform for building and running LLM applications. Its
resources (LLMClients, Plugins, Guardrails, Secrets, Custom Domains, ...) are
declared in YAML manifests (SAM, the Smarter Application Manifest), applied with
the `smarter` CLI or the REST API, and managed in a web console, a single-page
React app whose source is its own repository, smarter-sh/smarter-console. This
repository serves a pinned release of the console's build.

## What the project is for

When you describe Smarter (to the user, in docs, blog posts, READMEs, commit
bodies or anywhere else), lead with its purpose, not its stack, and always give
both of its goals equal weight:

1. **Building AI without code.** People who aren't programmers (prompt
   engineers, analysts, product managers) describe a production AI application
   in a short manifest, including the data and tools it can reach (web, SQL,
   APIs, MCP servers, documents) and the guardrails that govern it, and deploy
   it with one command. It is governed and contained from the first prompt, so
   organizations can adopt AI deliberately instead of letting unmanaged
   "shadow AI" spread.
2. **Teaching AI.** Smarter is a complete platform for teaching AI. Companies
   use it to train and retrain employees; universities (the University of
   British Columbia among them), bootcamps and workshop leaders use it to teach
   students, with 24 ready-to-teach courses, from prompt engineering to tool
   calling over private data. It is a real production platform, not a teaching
   toy, so learners build working AI applications from the first hour, on
   software they can later use at work. See `docs/source/smarter-instructor.rst`
   and the `smarter-course-design` skill.

It is free, AGPL-licensed, community-run open source; nothing is for sale.
Leaving out education is a wrong summary of the project, not a shorter one.

## Repository map

| Path                                 | What lives there                                                           |
| ------------------------------------ | -------------------------------------------------------------------------- |
| `smarter/smarter/apps/<group>/<app>` | Django apps, one per resource family, in three groups (see below)          |
| `smarter/smarter/lib`                | Framework code: manifest brokers, unittest helpers, django helpers         |
| `smarter-console-version.txt`        | The pinned web console release, which `make console` installs              |
| `docs/source`                        | Sphinx documentation, published to docs.smarter.sh                         |
| `.pre-commit-config.yaml`            | The authoritative lint and format standard                                 |
| `.github/workflows/`                 | Pipeline: test.yml on PRs to main, then build, deploy, publish (build.yml) |
| `Makefile`                           | Developer commands (`make coverage`, `make console`, ...)                  |

The apps are in three groups, each a folder of `smarter/smarter/apps/`:

| Group         | What belongs there                                                                                                      | Apps                                                                                                                                                              |
| ------------- | ----------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `core`        | What every other app depends on, and the platform's own resources                                                       | account, annotation, customdomain, docs, drf, infrastructure, journal, platform, secret                                                                           |
| `backoffice`  | The machinery behind an LLMClient (its tools, data, models, prompts, hosting), and the api and dashboard over all of it | api, connection, dashboard, guardrail, harness, llmhost, llmtool, mcpclient, mcpserver, orchestrator, prompt, provider, proxy, vectorsearch, vectorstore, visitor |
| `frontoffice` | The LLMClients that people use, and what they do with them; and `platform_admin`, which sets up the whole platform      | appbuilder, catalog, doodle, interview, llmclient, platform_admin                                                                                                 |

A new app goes in the group it belongs to. Its label stays its own name (`llmclient`), so moving an app between groups
changes no table or migration, and its Celery tasks keep the names they were given (see `TASK_NAME_PREFIX`).

`smarter/smarter/lib` sits below every app and imports nothing from `smarter.apps`, tests and `TYPE_CHECKING` imports
included (`smarter/smarter/tests/test_lib_layering.py`). Code that needs an app belongs in that app. A lib test uses
fixtures that need no app (Django's `User`, a local Pydantic model, a mock); a test of an app's code lives in the app.

Host path `smarter/smarter/<path>` is `/home/smarter_user/smarter/smarter/<path>`
inside the `smarter-api` container.

## Non-negotiable rules

1. **Never execute git write commands.** "Write a git commit" means output the
   command text. Never run `git commit`, `git add`, `git reset`, `git push`, or
   anything else that changes the repository's history or index. See
   `smarter-git-commits`.
2. **Never touch real infrastructure from tests.** The `smarter-api` container's
   kubeconfig points at the real EKS cluster, and its AWS and Route53
   credentials are live. Fake or mock every Kubernetes, DNS, ACM, and AWS call.
   See `smarter-infrastructure-safety`.
3. **Run the tests yourself, with `make docker-test`, in the background.** It
   is the only way to run them: it builds the image and runs the suite in
   shards. Verify every change with the whole suite, however small the change
   (the one exception, a migration that only changes help text, is in
   `smarter-python-testing`); `make docker-test LABELS=<test module>` is only
   for iterating on one module.
   Never `docker exec smarter-api ... manage.py test`: it runs on one core,
   against stale code. Never ask the user to re-run them. See
   `smarter-python-testing` and `smarter-docker-environment`. The host shell
   is zsh, which doesn't word-split variables: a file list in `$FILES` or flags
   in `$args` reach the command as one argument, and the result looks like a
   bug in the code. Use `xargs`, a function with `"$@"`, or an array. See
   `smarter-docker-environment`, "Shell notes".
4. **Don't build the Sphinx docs.** The build takes about 20 minutes. Check
   `:doc:` targets by file existence only. See `smarter-sphinx-docs`.
5. **The pre-commit hooks are the lint standard**, not ruff and not a generic
   style guide. See `smarter-code-quality`.
6. **The minimum Code coverage ratio** is 90% at the Django app or subsystem
   module levels. But we'd like at least 95% if that's achievable with moderate
   effort. Exercise common sense when deciding when "enough is enough".
7. **Long-lived caching goes through `@cache_results`.** For anything cached
   for 600 seconds or longer, use `from cache_results import cache_results`.
   Never hand-roll `cache.get()`/`cache.set()` with `django.core.cache`. See
   [Caching](#caching).
8. **Model structured data with Pydantic, not raw JSON.** Any sizable JSON that
   code builds, returns or reads gets a Pydantic model. No `list[Any]` or
   `dict[str, Any]` stand-ins. See [Pydantic over JSON](#pydantic-over-json).
9. **`Any` only when the value really can be anything.** If you can list the
   types a value can have, annotate with them. Repeated constructions use the
   `Smarter...Type` aliases in `smarter.lib.typing` (e.g. `SmarterDictType`
   for `dict[str, Any]`). See `smarter-python-typing`.
10. **Everything about initializing the platform is in `manage.py
initialize_platform`, and nowhere else.** That covers example resources, Stackademy, seed
    data, test databases and their users, and SQL scripts. Never put an initialization step
    in the Helm chart (`job-init.yaml`, a ConfigMap, a values flag), the
    Makefile (`docker-init`), docker-compose, a CI workflow or a deploy
    action, in this repository (helm/) or in smarter-deploy, and never
    suggest it. They only bring up what Django needs to start, then call
    `initialize_platform`. Data from another repository is fetched and applied
    by the command that handles that repository (`load_from_github`), which
    `initialize_platform` calls. If you find initialization logic outside it,
    propose moving it into `initialize_platform`. See
    `smarter-management-commands`.
11. **Never put a secret, credential or PII in a log entry**, in Python
    (`logger.*`, `print`) or JavaScript (`console.*`). In DEBUG mode the web
    console shows Smarter's log to ordinary users, so a leaked value in a log
    is as bad as one pushed to this public repository. Log ids, counts and
    masked values (`mask_identifier`, `mask_email`), never the value itself,
    and never a whole request, headers dict, settings object, manifest or
    exception that may carry one. Check every log call you write or change
    against this rule. See `smarter-logging`, "Never log secrets or PII".

## When the user reports that something didn't happen

If the user says that something didn't happen, e.g. "it did not create a release", "the deploy
didn't run" or "the page didn't change", that is a problem to fix, not a claim to debate. Don't
answer with evidence that it did happen somewhere else, e.g. a prerelease on `alpha` when they mean
`main`. Find out what is missing from their point of view, why, and fix it, or hand them the one
command or click that fixes it.

## Pattern-first workflow

Smarter is large and highly consistent. Almost every change has a precedent.

Before you design anything, look for the SAM kind that already does it, in the catalogue of kinds by purpose:
`../smarter-cookiecutter/{{cookiecutter.repository_name}}/skills/smarter-app-kinds/SKILL.md`. Every credential is a SAM
Secret, never a table or a setting of its own.

1. Identify what kind of change it is (new SAM resource, list page, Celery task,
   management command, doc page, test module, ...).
2. Find two or three existing implementations of the same kind. Prefer the
   newest: `guardrail`, `secret` and the llmclient Custom Domain are the
   reference SAM resources.
3. Read them in full and copy their structure, naming, docstrings, logging and
   error handling. Don't introduce a new pattern when one exists.
4. **Copy conventions, not code** ([ADR-033](../../docs/source/adr/033-dry.rst)).
   When the logic itself is the same, call the existing helper instead of
   writing it again, and search for one before writing your own. If you are
   about to write the third copy of something, in this change or across the
   codebase, extract it into `smarter/lib` (or the app that owns the concept)
   and switch every copy to it in the same change. An agent once wrote the same
   tool-result cache in three apps, each modeled on its app's nearest example,
   and one copy had a bug the others didn't. Don't merge code that only looks
   alike but answers to different rules (ADR-033, rule 7).
5. Make the change, then add or update its tests, docstrings and Sphinx page.
6. Run the hooks and the tests, and fix what they find.
7. When in doubt, refer to [docs.smarter.sh](https://docs.smarter.sh), which
   is a searchable ReadTheDocs site built from the Sphinx documentation in this repo.

When existing code disagrees with these skills, the code that is newest and
consistent with most of the codebase wins. Say so in your summary.

## One operation per line

Write Python for a reader who is learning Python. Each line does about one thing: one call, one
lookup, one comparison, one assignment. Clarity beats compactness, every time. If a line needs a
second read to understand, split it.

- **Name the steps.** Put each intermediate value in a variable whose name says what it is. The
  name is documentation that the reader gets for free.
- **Prefer a plain `for` loop with `if` statements** to a comprehension that filters, transforms
  and nests at once. A one-line comprehension that only maps or only filters is fine, e.g.
  `names = [pod.name for pod in pods]`.
- **Avoid chains** of `or` and `and` that pick a value (`a or b or c or (d if e else "")`), chained
  `.get()` calls (`(x.get("a") or {}).get("b")`), and nested conditional expressions. Write the
  `if` statements.
- **One condition per `if`** where you can. Two short, related conditions are fine.
- **Don't return a complex expression.** Compute it into a variable, then return the variable.

Too compact:

```python
problem = waiting or terminated or problem or (f"last restart: {last}" if last else "")
requests = [((c.get("resources") or {}).get("requests") or {}) for c in (pod.get("spec") or {}).get("containers", [])]
```

Clear:

```python
spec = pod.get("spec") or {}
requests = []
for container in spec.get("containers", []):
    resources = container.get("resources") or {}
    container_requests = resources.get("requests") or {}
    requests.append(container_requests)
```

Longer code that a newcomer reads once beats short code that an expert reads twice. Black wraps
long lines, but it doesn't make them simpler: that is your job.

## Comments

Comments are for the same reader: someone who is learning Python, and has never seen the idiom in
front of them. Smarter's code is used for teaching, so an unexplained line is a defect.

- **Explain a cryptic line right above it**: an index or slice with a meaning (`sys.argv[1:]`), a
  regular expression, a bit of shell, a flag such as `python3 -I`. Say what the thing is, what it
  contains, and what the syntax does.
- **Give the explanation there.** Don't send the reader to another function's docstring for it.
- **Write out a fixed format exactly**, item by item. "e.g." is for one example of many, never for
  something that is always the same.
- **Use the correct term**: a script has command-line parameters, not "words".
- **Say what the code does**, affirmatively, not what it doesn't do.
- **Leave plain code alone.** A comment that repeats a clear line is noise. Rename a variable or split
  the line first, then comment on what is still unclear.

```python
if __name__ == "__main__":
    # sys.argv is the list of command-line parameters that Python passes to this script:
    #
    #   sys.argv[0]               scripts/resize.py
    #   sys.argv[1] sys.argv[2]   --width <pixels>
    #
    # sys.argv[1:] means "from item 1 to the end": the parameters, without the script's name.
    command_line_arguments = sys.argv[1:]
    exit_code = main(command_line_arguments)
    sys.exit(exit_code)
```

When the user objects to a comment, work out what its reader needs to know and rewrite it for that,
rather than changing only the words they quoted.

## Imports

**No parent-relative imports.** Never write `from ..module import x` or `from ...module import x`.
Import from the absolute path instead, e.g. `from smarter.apps.backoffice.mcpserver.exceptions import
SmarterMCPServerToolError`, not `from ..exceptions import SmarterMCPServerToolError`. A
module in the same folder is imported with a single dot (`from .base import CloudDrive`), never by its
full path: the full path hides that the two modules sit side by side, and isort then sorts the import
in among the project's other imports instead of in the local section below them. A module is imported once:
never `from smarter.lib.django import waffle` beside `from smarter.lib.django.waffle import ...`. Keep
the module and use its names through it (`waffle.switch_is_active(waffle.SmarterWaffleSwitches.X)`):
a call through the module looks the function up when it runs, so a test's patch of
`smarter.lib.django.waffle.switch_is_active`, or of `<module>.waffle`, reaches it. A name imported on its
own is bound when the module loads, and neither patch reaches it; the tests then call the real
function, which once sent a test's search to the live GitHub API. The pre-commit hook `import-style`
(`scripts/import_style.py`) rewrites both, before isort runs.
When you move a module into a subpackage, convert the imports that would become `..` to
absolute ones, rather than adding dots. Older code still has some `..` imports; convert the ones
in a module you change, and don't copy them.

## Celery tasks: queue them from `tasks/queue.py`

Every Celery task of an app is queued by a `queue_<task>` function in the app's `tasks/queue.py`,
and by nothing else ([ADR-030](../../docs/source/adr/030-task-queues.rst), rule 10, issue #1098).
Nothing calls `<task>.delay()` or `<task>.apply_async()` anywhere else: not a view, a receiver, a
service, a management command, another app, or the task itself when it checks again later. Celery
Beat, which sends a task by its name, is the one sender outside `queue.py`. The newest examples
are `apps/backoffice/llmtool/tasks/` and `apps/core/journal/tasks/`.

- **The package.** `tasks/` holds one module per family of tasks (e.g. `plugins.py`,
  `tool_calls.py`), `queue.py`, and an `__init__.py` that exports the `queue_*` functions and no
  task. A module whose tasks only Beat sends is imported in `__init__.py` with `# noqa: F401`, so
  that Celery registers them. Everything else (helpers, records, `record_task_failure`) is
  imported from its own module, never re-exported from `__init__.py`.
- **Celery names are kept.** Each task names itself
  `@app.task(name=f"{TASK_NAME_PREFIX}.<function>", ...)`, with `TASK_NAME_PREFIX` in the app's
  `const.py`, so a task that moves keeps the name that Beat's schedule, the tool worker's
  registry and the messages waiting in Redis use.
- **A queue function** checks with reads alone, logs at DEBUG for each case where it doesn't
  queue, records what it queued when the resource has a status, passes ids and values (never model
  instances), takes a `countdown` when its task checks again later, and queues with
  `transaction.on_commit`. Outside a transaction, `on_commit` queues at once. The one exception is
  `queue_run_tool_call`, which sends at once and returns the `AsyncResult`, because its caller
  waits for the result in the same request.
- **Callers import from `tasks.queue`.** Import it inside the calling function when `queue.py`
  imports the caller's module, e.g. a service or a task that re-queues itself.
- **Tests patch the tasks once per class**, with the app's `Test<App>QueuedTasksMixin` in its
  `tests/base_classes.py` (e.g. `TestLLMToolQueuedTasksMixin`, `TestJournalQueuedTasksMixin`), a
  thin wrapper of `smarter.lib.unittest.queued_tasks.QueuedTasksPatcher`. It patches `delay` and
  `apply_async` on every task that `queue.py` holds, from `setUpClass` to `tearDownClass`, so
  nothing a test triggers reaches a real worker, and `self.<app>_tasks["<task>"]` holds the
  stand-ins. List it last among the bases. Don't patch a task by the dotted path of a caller's
  import: that misses every other caller.
- **Guard tests.** The app's `tests/test_tasks_queue.py` mixes in `QueueConventionTests`, with
  `queue_module`, `tasks_package`, `task_name_prefix`, `queued_task_names` and `not_queued` (the
  Beat-only tasks). It fails on any `.delay(` or `.apply_async(` outside `queue.py`, in the app or
  in another app, on a registered task with no queue function, on a renamed task, and on a
  package that exports a task. The repository-wide guard, `smarter/tests/test_task_queues.py`,
  fails on a queueing call outside every `tasks/queue.py`, `smarter/lib` included, on a task that
  nothing queues or schedules (its `NOTHING_SENDS` names the few that wait for a caller), on a
  Beat entry whose task doesn't exist, and on an app with a queue module but no guard tests. Both
  parse the code, so a docstring's `task.delay()` doesn't count, and `delay_through_breaker(task,
...)` does.
- **Adding a task:** write it in its module, with its name; add its `queue_<task>` to `queue.py`
  and both `__all__` lists; add it to `queued_task_names` (or `not_queued` for Beat); and call the
  queue function from wherever the work starts.

When splitting a `tasks.py` into a package, commit it in one commit: pre-commit stashes unstaged
changes but not untracked files, so a commit that leaves the deletion of `tasks.py` unstaged
puts it back beside the new `tasks/` package, and mypy's Django plugin crashes.

## GitHub Actions workflows

Keep a workflow's syntax and complexity to a minimum. Its YAML lists steps and passes
inputs; any logic goes in a Python module in `scripts/.github/workflows/<workflow>/` (`shared/` when several
workflows use it), with tests in `scripts/tests` (which `test.yml` runs). One Python module is always better than 100 lines of shell, `jq` and JSON
manipulation inside `run:` blocks. Those scripts use only the standard library and run with
`python3 -I` (the runner has no virtual environment). Slack messages go through
`scripts/.github/workflows/shared/slack_post.py`. Scheduled (cron) jobs don't live here: they are in smarter-sh/automation
(local checkout `../automation`), e.g. the API Contract Sync, Did You Know? and Pod Log Review jobs.

## Slack workspace

The Smarter Project's Slack workspace (`thesmarterproject`) has these channels. Post each kind of
message to the channel that owns it, and describe them this way in emails, docs and the console:

| Channel          | What goes there                                                         |
| ---------------- | ----------------------------------------------------------------------- |
| `#announcements` | Every announcement from blog.smarter.sh                                 |
| `#contributors`  | Private channel for the project's contributors                          |
| `#general`       | Posts that don't originate from smarter-sh/smarter                      |
| `#github-ci`     | All output of the GitHub app's subscriptions                            |
| `#help`          | Chat directly with the @Smarter Developer agent                         |
| `#releases`      | Releases from all smarter-sh repositories                               |
| `#smarter`       | Workflow results that are specific to the smarter-sh/smarter repository |

The bot (the Slack app Smarter Developer, `@smarter_developer`) has `channels:read` and
`channels:history`, and is a member of #smarter, whose newest messages the dashboard's Latest
Activity widget shows. Still, describe the channels from this table, not from what the bot lists.
The invite link is `smarter_settings.platform_branding_url_slack` (`{{ branding.url_slack }}` in templates);
don't hard-code it in Python or templates.

## Caching

`@cache_results` is the one way to cache results for an hour or longer. It is
the PyPI package cache-results (pinned in `smarter/requirements/`, source in
`../cache-results`, docs at https://docs.cache-results.smarter.sh/), imported
as `from cache_results import cache_results, lazy_cache`. It builds a deterministic key from the module,
qualified function name and bound arguments, stores results in Redis, skips
the cache until Django's apps are ready (importing `django.core.cache` too
early silently leaves it on a local-memory backend), caches `None` correctly,
and gives every decorated function an `.invalidate(*args)`. Its logger is
`cache_results.decorators`. A change to the decorator itself is made in the
cache-results repository, released, and then picked up here by bumping the pin.
The package depends only on Django: never add a dependency to it. Smarter adapts
it through the `CACHE_RESULTS` setting in `settings/base/cache.py`, which names the
package's colored `cache_results.colors.log_prefix` and Smarter's own hooks in
`smarter/smarter/lib/cache/hooks.py` (waffle-switched logging, Pydantic
arguments): the only cache code left in Smarter. Outside tests, only the cache
package and the `reset_cache` management command import `django.core.cache`,
and only inside functions.

- **Cache the expensive call itself**: the HTTP request, the third-party API
  call or the query, not a wrapper around a whole workflow. Cheap work such as
  filtering and formatting then runs on every call, against the cached raw
  result, so configuration changes apply immediately.
- **The signature is the cache key.** The decorated function's parameters must
  be, explicitly and one by one, everything that can change the result: every
  query parameter, filter and flag. Don't fold them into an opaque JSON string
  or an object id. Use plain values (str, int, bool, tuples), never model
  instances or `self`: pass `user.pk`, not `user`, and filter on `user_id`
  (see `UserProfile.get_cached_object()`). A model instance, or any object the
  key encoder doesn't know, runs the function uncached and logs an error once
  per process; it is never keyed by `str()`. Dataclasses and Pydantic models
  are fine, keyed by their fields. `@cache_results` raises `TypeError` on an
  instance method, because `self` would be part of the key. Classmethods and
  `async` functions are fine. A function defined inside a method that subclasses
  inherit keeps a `class_name: str = cls.__name__` parameter (see
  `get_cached_object()` in `metadata_with_ownership/lookups.py`): its qualified name
  names the class that defines it, so it is the same for every subclass.
- **Never pass a secret as an argument.** Arguments become the cache key and are
  logged on hits and misses when verbose cache logging is on. The normal pattern is an
  internal function, without the sensitive data, that can be decorated: pass a
  Secret's id, or nothing, and read the API key inside it (e.g.
  `SearchProvider.api_key(secret_id)` in `llmtool/plugin/web/providers/base.py`). For the same
  reason, never decorate a generic transport such as `safe_http.fetch()`, whose
  `headers` carry credentials.
- **Never cache a security check.** `safe_http.validate_public_url()` must
  resolve DNS fresh before every request. Caching it would widen the DNS
  rebinding window from milliseconds to the cache lifetime.
- **A per-object TTL** (e.g. a manifest's `cacheTtl`): decorate a function
  defined inside the method with a plain `@cache_results(timeout=<ttl>)`. A
  timeout of 0 stores nothing, so it needs no special case. See
  `ImageSearchPlugin.brave_images()` in `apps/backoffice/llmtool/plugin/image/search.py`.
- **Don't cache failures.** Raise inside the cached function and catch outside
  it, so that an error or empty result is never stored. See
  `get_cached_api_response` in `apps/backoffice/llmtool/plugin/api/tool_calls.py`. To remember a
  failure for less time than a success, wrap a short-TTL function that returns
  the result or the error inside a long-TTL one that raises on the error. See
  `cached_catalog_functions()` in `apps/backoffice/mcpclient/caching.py`.
- **Invalidating a nested function.** A key depends only on the function's
  module, name and arguments, not its timeout, so rebuilding the same nested
  function and calling `.invalidate()` with the same arguments works. See
  `invalidate_cached_catalog()`.
- **Short-lived values** (seconds to minutes) may still use `@cache_results`
  (e.g. `@cache_results(15)` in `plugin_meta.py`). For raw `get`/`set`, use
  `from cache_results import lazy_cache`, never `django.core.cache`.
- In tests, `SmarterTestBase` clears the cache. To drop one entry, call the
  decorated function's `.invalidate()` with the same arguments.
- **Tool calls go through `cached_tool_call()`** in
  `smarter/lib/cache/tool_results.py`, the one cache of tool results. It owns
  the key (a namespace, the tool's identity, its arguments as canonical JSON),
  never stores an error, and skips the cache at timeout 0. MCP tools, extension
  tools and the MCPServer's public tools use it; each caller decides only
  what may be cached and for how long. Don't write another one. Never cache a
  tool that writes, or whose result depends on who calls it.
- **A conversation's first message** has its answer cached by
  `apps/backoffice/harness/prompt_cache.py`, only when every tool
  it called is cacheable, as the `cacheable()` method of the tool's toolkit
  decides (the `Toolkit` protocol in `apps/backoffice/llmtool/toolkit.py`, asked
  through the base harness's `ToolCallDispatcher`). A new kind of tool is a new
  toolkit that implements the protocol, and a `load_toolkit(host)` in a
  `toolkit_loader.py` of its own app, listed in `apps/backoffice/llmtool/toolkit_loaders.py`
  ([ADR-050](../../docs/source/adr/050-toolkits.rst)). Never touch the harness for one:
  it keeps the prompt's toolkits by name, imports no toolkit's app
  (`test_harness_imports`), and refuses a function that two toolkits offer.
- A test that calls the same tool twice with the same arguments gets the cached
  result the second time: give each test its own arguments, or invalidate.

## Pydantic over JSON

Smarter prefers Pydantic models to wrangling large pieces of JSON: nested
`dict`s that are built key by key, renamed by string search, or read with
chains of `.get()`. The decision, and the reasons for it, are
[ADR-031](../../docs/source/adr/031-pydantic-over-json.rst). The SAM manifests (`smarter.apps.core.manifest.models`) and the
Smarter Chat api contract (`smarter.apps.backoffice.prompt.contract.models`) are the
reference implementations.

- **Build the response from the model**, then dump it
  (`model.model_dump(mode="json")`). Don't assemble a dict and validate it
  afterwards, and don't merely document it.
- **No `list[Any]` or `dict[str, Any]`.** A list holds a named model. A value
  that really is arbitrary JSON, such as a tool's result, is `pydantic.JsonValue`.
  It is exactly JSON, unlike `Any`.
- **Serialized Django ORM rows are models of the row**: exactly its fields, with
  `extra="forbid"`, built by a `from_model(row)` classmethod from the instance,
  not from a DRF serializer's `ReturnDict`. A foreign key is the related row's
  id. A field with `choices` is a `Literal`, plus a test that the `Literal`
  matches the model's choices. See `PromptChatApiOrmModel` and its subclasses.
- **A vendor's protocol uses the vendor's own types (ADR-031, rule 4).** Never
  write an OpenAI message, content part, tool call or completion as a dict
  literal, or read one with a string key: build and read them with the
  `openai` package's types (the `...Param` TypedDicts for what is sent,
  `ChatCompletion` and its models for what comes back). Build every message
  with the helpers in `smarter.lib.openai.messages` (`system_message()`,
  `user_message()`, `assistant_message()`, `tool_message()`, `reply()`,
  `content_text()`, `messages_json()` for a JSON record), never by calling a
  `...Param` TypedDict with a role, and, for a conversation's thread, the
  `SmarterThreadMessage` type and accessors in
  `apps/backoffice/provider/services/text_completion/lib/thread.py` (`role_of()`,
  `content_of()`, `with_content()`, `note_message()`). Tests too: a raw dict is
  only for deliberately invalid input, with a comment. When the SDK deprecates
  a field, mypy finds every use; hand-written JSON just stops working one day.
  A shape no vendor type covers is a Pydantic model with the fields the code
  reads, extra fields allowed only where providers add their own.
- **Message keys and roles are never string literals.** Every key and role
  of a chat message, OpenAI's and Smarter's together (`role`, `content`,
  `tool_calls`, `user`, `assistant`, `smarter`, `smarter_error`,
  `smarter_is_new`, ...), is named by the one class
  `smarter.lib.openai.enum.OpenAIMessageKeys`, in code and tests alike, e.g.
  `message[OpenAIMessageKeys.MESSAGE_ROLE_KEY] == OpenAIMessageKeys.USER_MESSAGE_KEY`,
  and its sets (`all_openai_roles`, `smarter_roles`, `client_roles`,
  `all_roles`) replace any list of roles. Its OpenAI roles are read from the
  `openai` package's types, so a deprecation fails on import. Never declare
  another class, set or `Literal` of roles or keys anywhere: an agent once
  deleted `OpenAIMessageKeys` for literals, then re-added duplicates of it, and
  the user had both undone. A key or role it lacks is added to it. Docstring
  examples of JSON are the one exception.
- **Transformations are methods** of the model, such as
  `PromptChatApiConfig.public()` and `.to_v1()`, not string-replacing helpers
  that run over dumped dicts.
- **The Python SDK mirrors the contracts.** smarter-python
  (`../smarter-python`) copies the chat and journal contracts' committed JSON
  Schemas and examples, and generates its SAM models from each kind's JSON
  Schema. A change to a contract or a manifest model is a change to the SDK's
  api too: say so in your summary.
- **When a model's JSON leaves the repository**, for example to a React app or
  the npm package, publish its JSON Schema
  (`pydantic.json_schema.models_json_schema`), generate the client's types from
  it, and test that the committed schema is current. See
  `smarter.apps.backoffice.prompt.contract.schema` and `make chat-contract`.
- **Before tightening a type**, validate it against real data: the rows in the
  local database, and a real response, not only the fixtures.

## Which skill to load

| Task                                                             | Skill                                  |
| ---------------------------------------------------------------- | -------------------------------------- |
| Adding or changing a SAM resource (manifest, broker, kind)       | `smarter-sam-resource`                 |
| A console page's Django view, list api, session, installed build | `smarter-django-react`                 |
| React code, Smarter Chat, stories, tests (smarter-console repo)  | `smarter-project-repositories`         |
| Python unit tests and coverage                                   | `smarter-python-testing`               |
| Syncing code into the Docker containers, running anything there  | `smarter-docker-environment`           |
| Code that calls Kubernetes, AWS, Route53, ACM, or Celery         | `smarter-infrastructure-safety`        |
| Model changes and migrations                                     | `smarter-migrations`                   |
| `manage.py` commands, example manifests, `initialize_platform`   | `smarter-management-commands`          |
| Probing the REST API by hand                                     | `smarter-api-testing`                  |
| The SAM JSON Schemas, example manifests and cli OpenAPI document | `smarter-api-contract`                 |
| Python docstrings                                                | `smarter-docstrings`                   |
| Logger calls: prefixes, levels, waffle switches, secrets         | `smarter-logging`                      |
| Reviewing a log: init job, backups, workers, dev server          | `smarter-log-review`                   |
| Reviewing a deployed environment's app, worker and beat pod logs | `smarter-pod-log-review`               |
| A failed GitHub Actions run, job or shard (a run url)            | `smarter-ci-failures`                  |
| kubectl against a deployed environment: pods, logs, events       | `smarter-kubectl`                      |
| Url patterns, url names, `reverse()`, `*_url` properties         | `smarter-url-names`                    |
| Text the web console shows, .po catalogs, adding a language      | `smarter-translations`                 |
| Type annotations, `Any`, the `smarter.lib.typing` aliases        | `smarter-python-typing`                |
| Any prose that people will read: articles, docs, courses         | `smarter-writing`                      |
| Sphinx pages                                                     | `smarter-sphinx-docs`                  |
| Lint, format, pre-commit                                         | `smarter-code-quality`                 |
| Writing a commit message                                         | `smarter-git-commits`                  |
| Creating or describing a pull request                            | `smarter-pull-requests`                |
| Publishing an extension's release to the extension registry      | `smarter-extension-registry`           |
| Code in the cli, an SDK, vscode-yaml or another smarter-sh repo  | `smarter-project-repositories`         |
| A course design for the Free Course Catalog (instructors docs)   | `smarter-course-design`                |
| A release announcement post for blog.smarter.sh                  | `blog.smarter.sh-release-announcement` |
| Any other article for blog.smarter.sh                            | `blog.smarter.sh-blog-post`            |
| Publishing or updating a post on blog.smarter.sh (WordPress)     | `blog.smarter.sh-publish`              |

## Definition of done

- The code follows an existing pattern.
- The Python has about one operation per line (see [One operation per line](#one-operation-per-line)).
- The tests cover it, and you ran them in the container. Report failures
  honestly, including pre-existing ones. Their fixtures come from the code
  that produces the data, not from dicts you typed (see `smarter-python-testing`,
  "Decide what to test from the user's path").
- You ran the user's path once, end to end, against the local dev server, and
  saw the result the user will see. Green tests and coverage don't count as
  this. If you couldn't, your summary says so.
- The pre-commit hooks pass on the changed files.
- No new or changed log call (Python or JavaScript) writes a secret,
  credential or PII.
- Public Python objects have docstrings, and user-facing features have a
  Sphinx page woven into the existing evergreen docs.
- Your summary says what changed, what you verified, and what you skipped.
