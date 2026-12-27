Smarter Authtoken
==================

Overview
--------

A Smarter Authtoken is an API key: a Django REST Framework authentication token that a program
sends to call the Smarter API, an LLMClient's chat, or a :doc:`Proxy <smarter-proxy>`. Smarter
keeps only a digest of the key's secret token, and shows the token once, when the key is issued.

An API key can be governed on its own, apart from the user who owns it:

- **Resource scope.** A key can be scoped to one resource, e.g. one Proxy, so that it calls that
  resource and nothing else. Any other request with it is refused, as if it had no key. A key
  without a scope may call the whole API, as its owner may.
- **Allowed networks.** A key can be limited to a list of networks, as CIDR ranges such as
  ``203.0.113.0/24`` or ``2001:db8::/32``, e.g. an office, a VPN or the servers of the program
  that uses it. A request with the key from any other address is refused with ``403 Forbidden``
  before the key is used. A key without networks may be used from anywhere. See
  :ref:`api-key-allowed-networks`.
- **Budgets.** A :doc:`Budget <smarter-budget>` can be attached to any key, scoped or not. Every
  charge that a request with the key incurs, through a Proxy or an LLMClient's chat, is charged
  to the key too, and once the key reaches one of its budget's limits, its requests are refused
  with ``402 Payment Required``, whatever they call.
- **Usage.** The key's requests, tokens and cost, per day, are kept with its charges.
- **Expiry.** A key can expire after a number of days, on a date (at the end of that day, UTC), or
  never.
- **Tags and annotations.** A key can be labeled, like any Smarter resource, so that hundreds of
  keys can be found, filtered and sorted.
- **Revoking.** A key can be revoked, and activated again, without being deleted. Deleting a key
  detaches its budgets. Deleting a resource deletes the keys scoped to it.

This gives the engineer or product manager building an AI solution direct control over who, and
what, can reach a given resource. An automated service or a team member can be issued a key
restricted to exactly the resource it needs, with a budget of its own, and with no broader access
implied.

The Manifest
------------

A manifest of the kind ``AuthToken`` declares a key: its owner, whether it is active, and the networks it may be used from.

.. literalinclude:: ../example-manifests/auth-token.yaml
   :language: yaml
   :caption: auth-token.yaml

.. note::

   ``SmarterAuthToken`` is the kind's former name. It was deprecated on 2027-01-01, and is planned to be removed on
   2028-01-01. Until then, a manifest with either name declares the same key. To migrate one, change its ``kind``. Existing
   keys are not affected: they authenticate as before, and keep their tokens.

Managing API keys in the web console
------------------------------------

A Proxy's detail, on the web console's **Proxies** page, has an **API Keys** tab: the keys scoped to
that Proxy. You issue a key there, with a name, a description, tags,
annotations (``key=value`` lines) and an optional expiry, and copies its token, with an example of
the provider's SDK that uses it. Each key shows its status, owner, tags, annotations, dates, when it
was last used, a chart of its tokens per day over the last 30 days, its
spending, tokens and requests, and the budgets attached to it, each with a bar of what the key has
spent against it, red when the budget blocks the key. Whoever may manage the key attaches and
detaches budgets, revokes or activates it, and deletes it.

The **API Keys** page lists every key that the user may see, a page at a time, with each one's
name, description, tags, owner, scope, when it was last used, when it expires, its dates and its
status. Every column but the actions sorts the list, the search box and a tag narrow it, and
**Create key** issues a key without a scope, with the same fields as the Proxy's tab. An API key's
detail there has a **Usage & Budgets** tab: the same view of that one key, whatever its scope.

Usage Reports
-------------

A Smarter API key reports its usage over time: every request sent with it, whatever its command, e.g. ``prompt``,
``apply`` or ``deploy``, which ones failed, and the LLM calls that its prompts took, with their tokens and cost, by
model, by Provider, and by the LLMClient or Proxy that made them, with the tools that they called. Its history lists
its requests one by one, newest first, and the summary lists every key that the user may read, with when each was
last used. See :doc:`/smarter-platform/system-administration/costs-and-auditing/usage-reports`.

Technical Reference
-------------------

See: :doc:`Smarter Django REST Framework <../smarter-framework/developer-reference/smarter-drf>`, and its
:doc:`API Key Manager <../smarter-framework/developer-reference/smarter-drf/api-key-manager>`.
