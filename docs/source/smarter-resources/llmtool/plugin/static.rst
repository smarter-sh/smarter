Static LLMTool Plugin
=====================

A static Plugin gives the LLM facts that you write in the manifest itself: a company's contact details, its opening hours,
its refund policy, this month's coupon codes. It is the simplest plugin to write, because it needs no database, api or
credential, and it is a good first plugin for anybody new to Smarter.

An LLM knows nothing of your business that it wasn't told. You could paste the facts into an LLMClient's system prompt, but
the LLM would then read all of them, and you would pay for them, with every message. A plugin keeps them aside until a
question calls for them.

How It Works
------------

The keys of ``spec.data.staticData`` name the subjects that the LLM may ask about. Smarter offers the LLM one tool, whose one
argument, ``inquiry_type``, is a choice among those keys, and answers each call with the value of the chosen key. In the
manifest below, the LLM can ask for ``contact``, ``biographical``, ``salesPromotions`` or ``couponCodes``, and a question about a
discount brings back the coupon codes alone.

So the names of the keys matter: they are all that the LLM reads before it chooses. Three rules follow from this:

- **Name each key for its contents**, e.g. ``refundPolicy`` rather than ``section3``.
- **Divide the facts by question.** Each call returns the whole value of a key, so a key for each kind of question keeps
  the answers short.
- **Nest a dictionary to offer both the whole and its parts.** The keys of a nested dictionary are choices too: ``hours``, with
  ``weekdays`` and ``weekends`` inside it, gives the LLM all three. The keys inside a list are not, so a list is always
  returned whole. Keep every key's name unique, since a call names a key without its path.

The LLM is offered the first 50 keys, unless the platform's administrator changed that limit
(``app_llmtool_plugin_max_data_results``).

The Manifest
------------

.. literalinclude:: /_example-manifests/smarter/plugins/static/everlasting-gobstopper.yaml
   :language: yaml
   :caption: everlasting-gobstopper.yaml

From `plugins/static/everlasting-gobstopper.yaml <https://github.com/smarter-sh/example-manifests/blob/main/smarter/plugins/static/everlasting-gobstopper.yaml>`__ in the :doc:`example manifests repository </smarter-framework/smarter-manifests/example-manifests>`.

- ``metadata.description`` is the tool's description, which the LLM reads to decide whether to call it. Say what the facts are
  about, and which questions they answer.
- ``spec.data.staticData`` is any JSON object.
- ``spec.prompt.systemRole`` is added to the LLMClient's system prompt whenever the plugin is offered. Use it to say how to use
  the facts.
- ``spec.selector`` says when the plugin is offered, as the next section describes.

An LLMClient uses the plugin by listing its name in ``spec.plugins``.

.. note::

   The manifest's ``kind`` is ``StaticPlugin``. Its former name, ``Plugin``, was deprecated on 2027-01-01 and is planned to
   be removed on 2028-01-01. Until then, a manifest with either name declares the same plugin. To migrate one, change its
   ``kind``, and apply it again.

.. _llmtool-plugin-selector:

When the LLM Is Offered a Plugin
--------------------------------

Every kind of plugin has a ``spec.selector``, whose ``directive`` decides which conversations the plugin is offered in:

- ``search_terms`` offers it once a person's message matches one of the ``searchTerms``, a list that this directive requires. A
  message matches a term that it has every word of, in any order. See :doc:`../nlp` for how typos and synonyms count.
- ``always`` offers it with every message. Choose this for a plugin that the LLMClient exists to use, and for one whose
  subject people may describe in words that you can't foresee.

Choosing Another Kind
---------------------

The facts change when you apply the manifest again, so a static Plugin suits a small set that rarely changes. Facts that
already live in a database are better read from there, with a :doc:`SqlPlugin <sql>`, and those behind a web api with an
:doc:`ApiPlugin <api>`. Long documents belong in a :doc:`Vectorstore <../../smarter-vectorstore>`, which finds the passages that
answer a question. A procedure for the LLM to follow is a :doc:`SkillPlugin <skill>`.

Technical References
--------------------

- Class Reference: :py:class:`smarter.apps.backoffice.llmtool.plugin.static.StaticPlugin`
- Django ORM Model: :py:class:`smarter.apps.backoffice.llmtool.models.PluginDataStatic`
- :doc:`SAM Broker <../sam/brokers/static-plugin>`
- :doc:`SAM Pydantic Class Reference <../sam/models/static-plugin>`

.. automodule:: smarter.apps.backoffice.llmtool.plugin.static
    :members:
    :undoc-members:
    :inherited-members:
    :show-inheritance:
