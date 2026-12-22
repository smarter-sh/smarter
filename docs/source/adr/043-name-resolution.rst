ADR-043: Name Resolution, or How a Name in a Manifest Becomes a Resource
=========================================================================

Status
------
Accepted. ``smarter.apps.core.account.utils.hierarchy.resolve_by_name()`` implements the main rule, and every
broker that names a shared resource calls it. The exceptions are listed under Decision, rule 6, and the code that
still does its own lookup is listed under Remaining Work.

Context
-------
A manifest refers to other resources by name. An LLMClient lists its plugins, guardrails, MCP clients and
vectorsearches; a SqlPlugin names its Connection; a Proxy names its Provider; an Orchestrator names the LLMClients
it runs:

.. code-block:: yaml

    kind: LLMClient
    spec:
      plugins:
        - stackademy_course_catalog
      guardrails:
        - pii_redaction

A name alone doesn't identify a row. Names are unique only per owner (each kind's ``UniqueConstraint`` is on
``user_profile`` and ``name``), and the account hierarchy (:doc:`ADR-036 <036-account-hierarchy>`) lets a user read
the resources of their own account, of the accounts that share with it, and of the Smarter account, which shares
with everyone. So ``pii_redaction`` may name the user's own guardrail, a copy that their IT department shares with
the whole company, and the built-in one that the Smarter admin owns, all at once. Something has to decide which
one the manifest means, and it has to decide the same way for every kind, or a manifest would mean one thing
in a plugin and another in an LLMClient.

Programming languages solved this problem long ago. A Python function can use the name ``len`` without knowing
whether it is a local variable, a name in an enclosing function, a module's global or the built-in function.
Python looks for it in a fixed order and uses the first one it finds. The Python Language Reference puts it in
one sentence: "When a name is used in a code block, it is resolved using the nearest enclosing scope."
(`Resolution of names <https://docs.python.org/3/reference/executionmodel.html#resolution-of-names>`__). Its
tutorial lists the order (`Python Scopes and Namespaces
<https://docs.python.org/3/tutorial/classes.html#python-scopes-and-namespaces>`__), which Python programmers know
as the LEGB rule:

- "the innermost scope, which is searched first, contains the local names"
- "the scopes of any enclosing functions, which are searched starting with the nearest enclosing scope"
- "the next-to-last scope contains the current module's global names"
- "the outermost scope (searched last) is the namespace containing built-in names"

Smarter's accounts are scopes in the same sense, and a manifest's names are resolved by the same rule.

Decision
--------
1. **A name resolver turns a name into a resource, nearest first.** It searches the scopes that the resource's owner
   can see, in order, and returns the first resource of that name. The scopes map onto Python's:

   .. list-table::
      :header-rows: 1

      * - Python
        - Smarter
        - Where it comes from in the code
      * - Local
        - The owner's own resources: those of their ``UserProfile``
        - rank 0 in ``precedence()``
      * - Enclosing
        - The owner's account
        - the first item of ``readable_account_ids()``
      * - Global
        - The accounts that share with the owner's account, nearest ``share_scope`` first, e.g. an IT department
          that shares with its company
        - the items that follow it
      * - Built-in
        - The Smarter account: the platform's Providers, built-in guardrails, Stackademy's plugins
        - at the end of the list, because its ``share_scope`` is the root, the farthest ancestor

   A nearer resource hides a farther one with the same name, exactly as a local variable named ``len`` hides the
   built-in function. A department that wants its own ``pii_redaction`` guardrail makes one by that name, and its
   members' manifests pick it up without a change.

2. **Names are resolved in the owner's scopes, never the caller's.** The scopes are those of the profile that owns
   the resource that holds the name, e.g. the plugin's owner, not of whoever applies the manifest or calls the
   tool. Python does the same, which is called lexical scoping: a function's names are looked up where the function
   was written, not where it was called from. It matters for security. A superuser can read every account, and a
   user with profiles in several accounts can read all of them. If a plugin that a member of HR wrote resolved its
   Connection with its author's permissions, it would find whatever its author can see, and HR's other members would
   read it through the plugin. Resolved in its owner's tree, the same manifest finds the same Connection whoever
   wrote it.

3. **Ties go to the most recently updated resource.** Two resources of one name in the same scope (two members of
   one account each own a ``pii_redaction``) are equally near. The one updated last wins, so the order is
   predictable, and changing a resource is a way to bring it forward.

4. **A name that resolves to nothing is the manifest's mistake.** Python raises ``NameError``. A resolver raises the
   model's ``DoesNotExist``, or returns ``None``, and the broker turns it into ``SAMBrokerNotFoundError``, which the
   cli api answers with 404. Its message says that the resource doesn't exist or isn't shared with the owner, so it
   never reveals whether a resource of that name exists in an account the owner can't read.

5. **One helper does it for every kind** (:doc:`ADR-033 <033-dry>`).
   ``smarter.apps.core.account.utils.hierarchy.resolve_by_name(queryset, name, user_profile)`` takes any kind's
   manager and does all of the above in one query. ``resolve_by_name_or_none()`` is the same, returning ``None``
   instead of raising, for brokers that write their own not-found error. A broker's resolver is then a few lines:
   a method named ``resolve_<kind>`` that passes its kind's manager and its owner's profile.

6. **Credentials and the platform's registries have narrower scopes.** The LEGB rule fits resources that are
   meant to be shared. Some names must not reach that far:

   - **A Secret is resolved in the owner's account only**: their own, else one of their account's that they may
     manage (``smarter.apps.core.secret.utils.resolve_secret``, offered to the core as the platform service
     ``RESOLVE_SECRET``). A resource that sends a credential to a url of its owner's choosing (an MCPClient, a
     Proxy, a Vectorsearch, an LLMClient's authentication) could otherwise send the platform's provider api keys to
     a server that its owner controls. It has the Local and Enclosing scopes and stops at the account.
   - **A web search api key may also come from the Smarter account**, through
     ``SecretQuerySet.with_use_permission_for()``, because Smarter itself fixes the endpoint that receives it, and
     never shows its value. This is the only use of a Secret beyond the owner's account.
   - **An api key (``SmarterAuthToken``) is the user's own**, and nobody else's: Local only.
   - **An Extension is found by its slug** among those installed on the platform, then checked with
     ``Extension.is_available_to(account)``. Extensions are a platform-wide registry, like Python's built-ins,
     with no owner's copy to prefer.
   - **A qualified name skips the search.** An Orchestrator's harness may give ``accountNumber`` with an
     LLMClient's name, and then means that account's LLMClient, as ``os.path`` means the ``path`` of ``os``.

7. **A broker resolves when the manifest is applied, and stores the row it found.** The LLMClient's join rows
   (``LLMClientPlugin``, ``LLMClientGuardrails``, ...), a SqlPlugin's Connection and a Vectorsearch's Vectorstore
   are foreign keys, set by ``apply``. A nearer resource of the same name created later takes effect the next time
   the manifest is applied. The one exception is a Proxy, whose name arrives in each request's url, so
   ``smarter.apps.backoffice.proxy.services.resolve_proxy`` resolves it on every call. There the name belongs to
   the request, not to a stored resource, so it is resolved in the scopes of the user who sends the request.

Reading the code
~~~~~~~~~~~~~~~~
Start at a broker's ``resolve_<kind>`` method, e.g. ``LLMClientBrokerRelations.resolve_guardrail`` in
``smarter/apps/frontoffice/llmclient/manifest/brokers/llmclient/relations.py``. Its caller, ``_apply_guardrails``,
loops over the names in the manifest, resolves each one, raises ``SAMBrokerNotFoundError`` for a name that resolves
to nothing, and links the rest. The method itself calls ``resolve_by_name_or_none(Guardrail.objects, name,
self.user_profile)``. ``self.user_profile`` is the owner of the LLMClient being applied (rule 2).

``resolve_by_name()`` then does four things, in this order:

1. ``readable_account_ids(user_profile.account_id)`` returns the accounts whose resources the owner may read,
   nearest first: the owner's account, then the accounts that share with it, ordered by how near their
   ``share_scope`` is, ending with the Smarter account. The list is cached, and ``Account.save()`` clears the cache
   whenever the tree or its sharing changes (ADR-036, rule 7). This list is the scope chain.
2. It filters the kind's rows to that name and those accounts, in one query.
3. ``Model.restrict_readable()`` removes the rows that the owner may not see even inside those accounts, e.g.
   another member's private resources.
4. ``precedence()`` ranks what is left: 0 for the owner's own resource, then the position of the resource's account
   in the scope chain plus one, then the most recently updated. The lowest rank wins.

A resolver that doesn't call ``resolve_by_name()`` should be one of the exceptions of rule 6. Its docstring says
which, and why.

Remaining Work
~~~~~~~~~~~~~~
- ``SAMProxyBroker.resolve_secret`` and ``smarter.apps.backoffice.proxy.custom_domains.resolve_custom_domain``
  each repeat the account-only lookup of rule 6 (own, else the account's newest, private rows hidden) instead of
  calling a shared helper. They hide private rows with ``restrict_readable()``, where ``resolve_secret`` lets only
  an account's administrators name a Secret that they don't own, so the three don't yet agree on who may name
  another member's Secret.

Alternatives Considered
-----------------------
- **Require a qualified name everywhere** (an account number with every name). Nothing would be ambiguous, but every
  manifest would hard-code the accounts it runs in. A course's example manifests, applied by hundreds of students in
  their own accounts, could no longer name the platform's built-in guardrails and Stackademy's plugins, and a
  department could not override a shared resource. Qualified names remain available where they are needed (rule
  6).
- **Refuse an ambiguous name.** Every new resource of a common name would break the manifests of every account
  below it. Python doesn't refuse a local variable named ``len``; shadowing is how a nearer scope customizes a
  farther one.
- **Resolve in the caller's scopes** (dynamic scoping). The same manifest would mean different resources for
  different users, and a plugin would grant whatever its caller can read (rule 2).
- **A lookup per kind**, as ``SqlPlugin``, ``ApiPlugin`` and the Proxy each had before ADR-036. They drifted apart,
  and each needed its own tests of the order.

Consequences
------------
**Positive:**

- A manifest means the same resources whoever applies it, and its owner's account decides them.
- Shared resources can be overridden by name, without changing the manifests that use them.
- Every kind resolves in one query against a cached list of accounts.
- A new kind that names another kind needs a three-line ``resolve_<kind>`` method and no new rules.

**Negative:**

- A name may resolve to a resource in another account, which can surprise its owner. The console shows each linked
  resource's owner, and the resolver logs the id and account id of what it chose.
- Creating a resource can change what other manifests resolve to the next time they are applied, when it is nearer
  than the one they use now.
- Credentials don't follow the rule (rule 6), so a reader has to know which kinds are exceptions.

Related ADRs
------------
- :doc:`ADR-033: Don't Repeat Yourself <033-dry>`
- :doc:`ADR-036: Account Hierarchy <036-account-hierarchy>`
- :doc:`ADR-042: Resolvers <042-resolvers>`, a different problem that shares the word: how the core reaches code
  in the apps above it
- :doc:`ADR-037: Orchestration Runtime <037-orchestration-runtime>`
