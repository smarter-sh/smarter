API LLMTool Plugin
==================

An ApiPlugin lets an LLMClient use a web api: to look up a course, check a promo code or open a ticket in a system that you
already run. Its manifest describes one request, and Smarter makes a tool of it. The LLM supplies the values, Smarter sends
the request, and the LLM answers from the response. It takes no code.

How It Works
------------

Two manifests share the work. An :doc:`ApiConnection <../../smarter-connection>` says how to reach the api: its base url, its
authentication method and the :doc:`Secret <../../smarter-secret>` that holds its key. The ApiPlugin says what to ask of it.
Several plugins can share one ApiConnection, and none of them, nor the LLM, ever holds the key.

When the LLM calls the tool, Smarter puts each of its arguments in the request:

1. An argument named in the ``endpoint``, e.g. ``{course_code}`` in ``/courses/{course_code}/``, becomes part of the path.
2. In a ``GET`` or ``DELETE`` request, the others become query string parameters, beside the manifest's ``urlParams``.
3. In a ``POST``, ``PUT`` or ``PATCH`` request, the others become fields of the JSON ``body``, beside the manifest's own.

An argument replaces a value of the same name in the manifest, so ``urlParams`` and ``body`` can hold defaults. An optional
argument that the LLM leaves out isn't sent.

The Manifest
------------

This plugin searches the course catalogue of Stackademy, the example university of Smarter's courses:

.. code-block:: yaml

    apiVersion: smarter.sh/v1
    kind: ApiPlugin
    metadata:
      name: stackademy_api
      pluginClass: api
      description: Searches Stackademy's course catalogue by subject and by cost.
      version: 1.0.0
    spec:
      connection: stackademy_catalog_api   # the name of an ApiConnection
      apiData:
        endpoint: /api/v1/demos/stackademy/course-catalogue/
        method: GET
        parameters:
          - name: description
            type: string
            description: The subject that the student wants to study.
            enum: [AI, mobile, web, database, network, neural networks]
          - name: max_cost
            type: number
            description: The most that the student is willing to pay for a course.
        limit: 10
      prompt:
        provider: openai
        model: gpt-6-luna
        systemRole: You are a student advisor. Recommend only courses that the catalogue returns.
      selector:
        directive: always

- ``metadata.description`` is the tool's description, which the LLM reads to decide whether to call it.
- ``connection`` names the ApiConnection.
- ``apiData.endpoint`` is the path, which Smarter adds to the ApiConnection's base url.
- ``apiData.method`` is ``GET`` by default.
- ``apiData.parameters`` are the values that the LLM chooses, at least one. Each has a ``name``, a ``type`` (``string``,
  ``number``, ``integer``, ``boolean``, ``object`` or ``array``) and a ``description``, and may be ``required`` or limited to an
  ``enum``.
- ``apiData.urlParams`` (a list of ``key`` and ``value``), ``headers`` (a list of ``name`` and ``value``) and ``body`` are sent with
  every request. Keep credentials out of them, since anybody who can read the plugin reads its manifest: the
  ApiConnection adds the authentication header.
- ``apiData.limit`` is the most records that the LLM receives, 100 by default and at most 1,000.

``spec.selector`` and ``spec.prompt`` are the same for every kind of plugin: see :ref:`llmtool-plugin-selector`.

Describe the parameters with care, because their descriptions are the LLM's only guide to the api. An ``enum`` serves it
best wherever the api expects one of a few words. Without the one above, a student who asks about "machine learning" could be
told that there are no such courses, when the catalogue lists them under AI.

Reading and Writing
-------------------

A ``GET`` response is cached for an hour, so a repeated question costs the api nothing. Requests of every other method are
sent each time.

A plugin whose method is ``POST``, ``PUT``, ``PATCH`` or ``DELETE`` can change something in the other system. The LLMClient can make each such
call wait until a person agrees to it: see Approving Tool Calls in :doc:`../../smarter-llmclient`. Give the ApiConnection a
key that may do only what the application needs, since it limits what any mistake can do.

When a request fails, or the api returns nothing, the LLM receives an empty answer, and the reason is in Smarter's log. Say
in ``systemRole`` what to tell the person in that case, or the LLM may guess.

The Signed-in User
------------------

An application whose users sign in can let each of them see their own records. Write ``{smarter_user_id}`` in the
``endpoint``, or in a value of ``urlParams``, ``headers`` or ``body``, e.g. ``/students/{smarter_user_id}/grades/``. Smarter puts the
user's id there itself, so nobody can talk the LLM into asking for somebody else's grades. The plugin is then offered only to
people who are signed in. See Tools That Know the User in :doc:`../../smarter-llmclient`.

Network Limits
--------------

Smarter calls the api from its :doc:`tool worker </smarter-framework/smarter-on-kubernetes/tool-worker>`, an isolated sandbox that
reaches public addresses only, on ports 443 and 80. An api on a private network needs an address that the internet can reach.

Choosing Another Kind
---------------------

If the service offers an MCP server, an :doc:`MCPClient <../../smarter-mcpclient>` gives the LLM all of its tools from one
manifest. To read a database directly, use a :doc:`SqlPlugin <sql>`. When one answer takes several requests, or some
calculation between them, write an :doc:`Extension </smarter-framework/smarter-extensions>` in Python.

Technical References
--------------------

- Class Reference: :py:class:`smarter.apps.backoffice.llmtool.plugin.api.ApiPlugin`
- Django ORM Model: :py:class:`smarter.apps.backoffice.llmtool.models.PluginDataApi`
- :doc:`SAM Broker <../sam/brokers/api-plugin>`
- :doc:`SAM Pydantic Class Reference <../sam/models/api-plugin>`

.. automodule:: smarter.apps.backoffice.llmtool.plugin.api
   :members:
   :undoc-members:
   :inherited-members:
   :show-inheritance:
