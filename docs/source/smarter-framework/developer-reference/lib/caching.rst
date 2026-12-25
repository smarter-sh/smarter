Smarter Caching
=================

Smarter caches in Redis with :func:`~cache_results.decorators.cache_results`, which caches a function's
result under a key built from its module, qualified name and arguments, and gives the function an
``invalidate()``. It decorates regular functions, ``async`` functions and classmethods, but refuses
instance methods, because ``self`` would be part of the key. Concurrent callers in one process that
miss the same key wait for the first to compute it, and calls made before Django's apps are ready run
uncached. ``async`` functions read and write the cache without blocking the event loop. Its logs
name the cached function and the type of its result, never the result itself.

Arguments must be plain values: strings, numbers, booleans, ``None``, and lists, tuples, dicts and
sets of them, plus datetimes, Decimals, UUIDs, classes, dataclasses and Pydantic models. Any other
argument, such as a model instance, runs the function uncached and logs an error that names the
function and the argument's type, once per process. Pass the instance's id instead. ``str()`` of an
object is never used as a key: two rows with the same name would share an entry, and an object
without its own ``__str__`` would have a new key in every process.

The decorator is the standalone package `cache-results <https://pypi.org/project/cache-results/>`__,
which depends only on Django and is published under the MIT license, with its own documentation at
`docs.cache-results.smarter.sh <https://docs.cache-results.smarter.sh/>`__. Smarter installs it from
PyPI, and code imports it as ``from cache_results import cache_results``. Raw ``get()`` and ``set()``
go through the package's :data:`~cache_results.lazy.lazy_cache`, Django's cache imported only
once Django is ready, never through ``django.core.cache``. The ``CACHE_RESULTS`` setting (see
:mod:`cache_results.conf`) names the cache alias, the default timeout, a key prefix and version that can
abandon every cached result at once, the key encoder, and the logging hooks.
:mod:`smarter.lib.cache.hooks` connects them to Smarter: the default timeout is
``smarter_settings.subsystem_cache_expiration``, logging follows the ``CACHE_LOGGING`` waffle switch, the
key encoder accepts Pydantic models, and the package's :func:`~cache_results.colors.log_prefix`
colors log messages. These hooks stay in Smarter because they need Pydantic, django-waffle and
Smarter's settings, which the package doesn't depend on.

The web console's resource lists build on it: each list api caches its pages per user, the React
lists keep the pages they showed in the browser, and saving or deleting a resource makes its list's
cached pages stale at once. See :doc:`/smarter-resources/account/listview`.

When Redis Is Unavailable
-------------------------

Requests keep being served while Redis restarts or can't be reached. A ``@cache_results`` function
computes its result uncached. :data:`~cache_results.lazy.lazy_cache` mirrors Django's cache api, so it
raises the backend's errors, and each caller on a request's path catches
:data:`smarter.lib.cache.exceptions.CACHE_EXCEPTIONS`, logs one warning line without a traceback, and
does without the cache:

- waffle switches are read from the database;
- the console's page asks the CDN's bucket whether its build is uploaded (see
  :mod:`smarter.lib.django.static_storage`);
- the api's rate limits, the sign-in limit included, let every request through (see
  :mod:`smarter.lib.django.throttling`), and the middlewares that block clients probing for sensitive
  files or sending too many 404s stop counting, so no client is blocked until Redis is back;
- Content Security Policy violations are logged every time, rather than once an hour.

Signed-in console pages still need Redis, which holds the sessions.

None of this waits long. Each cache call would otherwise first wait out a socket timeout, two
seconds to connect or five for a command, and a request makes about 25 of them, so while Redis
drops packets, e.g. while its pod moves to another node, a request would take minutes. Both caches
use :class:`smarter.lib.cache.client.CircuitBreakerClient`, whose circuit breaker opens at the first
command that can't reach Redis: for the next ``CACHE_CIRCUIT_BREAKER_SECONDS`` (5), every command
fails at once, without a network round trip, and the callers above degrade as they do during any
outage. Then one command tries Redis again, and caching resumes as soon as it succeeds. Each process
logs one warning when its breaker opens, and one line when it closes, rather than one per call.

The Celery broker is Redis too, usually the same server. A request that queues a task, such as a
journal entry, goes through the same breaker with
:func:`smarter.lib.celery_conf.publish.delay_through_breaker`, so while the breaker is open the
journal saves its entry at once rather than waiting for the broker, and a publish that does try
Redis waits at most ``CACHE_SOCKET_TIMEOUT`` (5 seconds), the broker's ``socket_timeout``.

Tool Calls and Prompts
----------------------

A prompt that calls tools spends most of its time waiting for them: an MCP server, a web search,
a database. So Smarter caches the result of every tool call that can be cached, for about an hour,
by the tool and its arguments, whichever LLMClient or conversation makes the call. Every kind of
tool caches through one function, :func:`smarter.lib.cache.tool_results.cached_tool_call`, which
owns the rules: the key is the kind of tool, what identifies it, and its arguments as canonical
JSON; a result is JSON, so it can be shared; an error is never stored, whether the tool raises it
or returns it (``Error: ...`` text, or an object with an ``error`` key); and a timeout of 0 skips
the cache. Each kind decides only what
may be cached and for how long:

- **MCP servers.** The results of the tools that an MCP server marks read-only (``readOnlyHint``),
  and of resource reads, are cached for the MCPClient's ``cacheTtl``, an hour by default. Other
  tools may change something, so they are called every time.
- **Plugins.** Each plugin caches its remote calls: an ApiPlugin's GET requests and a SqlPlugin's
  queries for an hour, web searches for their manifest's ``cacheTtl``. See
  :class:`smarter.apps.backoffice.llmtool.const.PluginCacheTtl`.
- **Extensions.** A tool that sets
  :attr:`~smarter.apps.backoffice.llmtool.extension.protocol.SmarterExtensionTool.cache_ttl` has its results
  cached, by its arguments and the Extension's settings. Extension tools can depend on who calls
  them, so the default is no caching.
- **The MCPServer** caches the results of its own public tools for an hour, until a repository is
  indexed again. See :mod:`smarter.apps.backoffice.mcpserver.protocol.caching`.

In an authenticated chat session, the result of a tool that may know who the user is gets the user's
hash in its key, so that each user has cached results of their own: a plugin that uses
``{smarter_user_id}``, an MCPClient with ``sendUserId``, and every Extension's tools. The user's id
itself is in no key. See :mod:`smarter.apps.backoffice.llmtool.end_user`.

The LLM's answer to the first message of a conversation is cached too, for
``smarter_settings.subsystem_cache_prompt_response_expiration`` seconds (``SMARTER_SUBSYSTEM_CACHE_PROMPT_RESPONSE_EXPIRATION``,
an hour by default, 0 to disable). A first message has no conversation before it, so the same
message, sent to the same LLMClient, gets the same answer, and the LLMClient's
``appExamplePrompts`` arrive word for word. The key is a hash of the message, normalized for case,
whitespace and trailing punctuation, with the LLMClient, when it last changed, its provider, model
and settings. If any of the LLMClient's tools may know who the user is, the key has the signed-in
user's hash too. A cached answer is returned without calling the LLM or its tools, and costs no tokens.
Later messages are never cached, because their answers depend on the conversation, and a first
message whose LLM called a tool that can't be cached, or failed, isn't either. See
:mod:`smarter.apps.backoffice.provider.services.text_completion.lib.prompt_cache`.

.. toctree::
   :maxdepth: 1
   :caption: Technical References

   caching/client
   caching/exceptions
   caching/hooks
   caching/tool-results
   caching/broadcast
