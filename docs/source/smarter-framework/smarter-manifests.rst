Smarter API Manifests (SAM)
=============================

Smarter provides declarative AI resource management, and Smarter API Manifests (SAM) are the declarations.
A manifest states what an AI resource should be (an LLMClient, a Plugin, a Guardrail, a Secret) and not
the steps needed to build it. You apply the manifest, and Smarter makes the resource match it: it creates the
resource if it does not exist and updates it if it does. Applying the same manifest twice gives the same result
(ie it is idempotent), so manifests can be kept in version control, reviewed like code, and
applied repeatedly across environments. The model is the one that `Kubernetes <https://kubernetes.io/>`__
made familiar, and SAM manifests are deliberately shaped like the manifests that ``kubectl apply`` accepts.

.. image:: https://cdn.smarter.sh/docs/smarter-framework/smarter-manifest.png
  :alt: Example of a Smarter API Manifest
  :width: 100%

Behind each declaration, the Smarter API does the imperative work: database writes, AWS cloud infrastructure
operations and Kubernetes orchestration. You and your team describe the desired state of your AI resources, and
the platform works out how to get there.

Every manifest is validated against a strongly typed schema built with `Pydantic <https://docs.pydantic.dev/>`__.
Each resource kind has its own Pydantic model, so a manifest with a missing field, a wrong type or an invalid value
is rejected with a precise error before anything is changed. The same models generate the JSON Schema that the
Smarter API publishes for each kind.

Smarter manifests are utf-8 text documents, formatted as either YAML or JSON. The Smarter API that accepts them is
described by an `OpenAPI Specification v3.x <https://spec.openapis.org/oas/latest.html>`__ document. The manifest
framework has two parts. Its engine, the base Pydantic models and the abstract broker, is the core app
`smarter/apps/core/manifest <https://github.com/smarter-sh/smarter/tree/main/smarter/smarter/apps/core/manifest>`__,
which is built on the account app, because every resource is owned by a user. Its vocabulary, which needs no app
(parsing, keys, enums, errors, record locators and templates), is in
`smarter/lib/manifest <https://github.com/smarter-sh/smarter/tree/main/smarter/smarter/lib/manifest>`__. Each kind's
own models and broker live in the app that owns the kind, and the API that applies manifests is in
`smarter/apps/backoffice/api <https://github.com/smarter-sh/smarter/tree/main/smarter/smarter/apps/backoffice/api>`__.
The Smarter API can manage `escaped <https://en.wikipedia.org/wiki/Escape_character>`__ representations of characters
outside of the utf-8 standard.

Manifest Structure
------------------

The basic structure of a Smarter API Manifest (SAM) YAML document includes the following key sections:

- **apiVersion**: Specifies the version of the API schema that the manifest adheres to, ``smarter.sh/v1``.
- **kind**: Indicates the type of resource being defined, for example ``Account``, ``LLMClient``, ``SqlPlugin``,
  ``Secret`` or ``Guardrail``. Each kind has a page under :doc:`/smarter-resources`.
- **metadata**: Identifies and describes the resource: its ``name``, ``description``, ``version``, ``tags`` and
  ``annotations``. Every kind shares these fields, and some kinds add their own, for example a plugin's
  ``pluginClass``. See `Metadata`_ below.
- **spec**: Defines the desired state and configuration of the resource. The spec section varies considerably by resource kind.
- **status**: (Optional) Provides information about the current state of the resource. This section is read-only and managed by the system.
  Its ``recordLocator``, e.g. ``llmclient-rMTAwMDAxMwx``, identifies the resource's row, and leads to its page in
  the web console. A resource's dependency tree lists, recursively and by record locator, every resource
  that a resource uses: an LLMClient's Provider, its plugins, their Connections, and those Connections'
  Secrets. See :doc:`smarter-manifests/record-locators`.

.. code-block:: yaml

    apiVersion: smarter.sh/v1
    kind: LLMClient
    metadata:
      name: stackademy_sql
      description: Stackademy University course catalogue inquiries using the Stackademy SQL plugin.
      version: 1.0.0
      tags:
        - stackademy
        - sql
      annotations:
        acme.com/finance/cost-center: "4410"
        acme.com/support/owner: data-platform-team
    spec:
      # the LLMClient's configuration

In addition to this basic structure, there are also a number of important style conventions that
Pydantic helps to enforce for SAM manifests:

- YAML fields use ``camelCase`` naming convention.
- Resource names, and values that in effect are foreign keys, that is, references to other resources by name,
  use ``snake_case`` naming convention.

Pydantic is also instrumental in validating the rules and relationships between individual fields
within a manifest, ensuring that manifests are well-formed and adhere to the expected structure. The Smarter API
must be able to read, validate, and correctly execute the commands necessary to bring the real-world
resources defined in the manifests in sync to the declaration of the manifest.

Metadata
--------

Every kind's metadata is validated by
:class:`~smarter.apps.core.manifest.models.AbstractSAMMetadataBase`, and stored on the resource's Django model by
:class:`~smarter.apps.core.platform.models.MetaDataModel`, the base class of every resource model.

- **name** (required): the resource's name, unique among the resources of its kind that the same user owns. It must be URL-friendly and
  less than 50 characters long. Smarter converts it to ``snake_case``, and logs a warning when it does.
- **description**: a brief description of the resource, ideally under 255 characters. The key is required, but its
  value may be empty.
- **version**: a `semantic version <https://semver.org/>`__, for example ``1.0.0``. The key is required, but its
  value may be empty.
- **tags** (optional): a list of short labels. See `Tags`_.
- **annotations** (optional): a map of keys to string values, as in Kubernetes. See `Annotations`_.

Tags
~~~~

Tags are short, free-form labels that categorize resources, for example by project, team or environment:

.. code-block:: yaml

    metadata:
      tags:
        - stackademy
        - production

Each tag must consist of URL-friendly characters, and may contain spaces. Smarter stores tags with
`django-taggit <https://django-taggit.readthedocs.io/>`__, so they are shared across resources, and any Django code
can find the resources that carry a tag:

.. code-block:: python

    from smarter.apps.frontoffice.llmclient.models import LLMClient

    LLMClient.objects.filter(tags__name="production")

Tags answer the question "which resources belong to this group?". They hold no values. Use annotations when you
need to attach data to a resource.

.. _sam-sharing:

Sharing
~~~~~~~

Every resource that a user owns is private unless its manifest shares it:

.. code-block:: yaml

    spec:
      sharing: shared

- ``private``, the default: only its owner sees it. It is in nobody else's lists or searches, and nobody else can
  name it in a manifest. That includes the administrators of the owner's account. The platform's superusers do see
  it.
- ``shared``: the members of the owner's account, and of the accounts that it shares its resources with, see it too,
  and the account's administrators can manage it. A :doc:`Secret </smarter-resources/smarter-secret>` is stricter:
  sharing it lets the account's administrators manage it, and the members' web search and image search plugins
  use it, but the members still don't see it.

Share a resource before you share another one that names it. For example, a colleague who applies a manifest that
names your SqlConnection needs that connection to be shared, while a colleague who only chats with your shared
LLMClient doesn't: the LLMClient uses its own resources on their behalf.

``sharing`` is optional, and its default is ``private``. Applying a manifest that leaves it out makes the resource
private, even if it was shared before, so keep it in the manifest of a resource that you share. A clone is private,
whoever shared the original. Only the resources of the Smarter account, which are for every account, default to
``shared``.

Accounts, Users and Budgets aren't owned by a user, and chat sessions and api keys have rules of their own, so
their manifests have no ``sharing``.

.. _sam-annotations:

Annotations
~~~~~~~~~~~

Annotations attach your own data to a resource, as a map of keys to string values. They work as
`annotations do in Kubernetes <https://kubernetes.io/docs/concepts/overview/working-with-objects/annotations/>`__,
and serve the same purpose: they let other software associate a resource with something it knows about, for
example the record that mirrors it in a CRM or a CMDB, or a setting that a legacy system should apply to it.

.. code-block:: yaml

    metadata:
      annotations:
        acme.com/crm/account-id: A-10042
        acme.com/finance/cost-center: "4410"
        acme.com/compliance/reviewed: "true"
        acme.com/support/runbook: |
          Page the data platform on-call engineer.
          Escalate to the vendor after 30 minutes.

The rules are those of Kubernetes, with one extension:

- **Keys** are ``prefix/name``. The prefix is optional, and is a lowercase DNS subdomain of at most 253
  characters, such as ``acme.com``, that names who owns the key. The name is one or more segments separated by
  slashes, such as ``crm/account-id``. Kubernetes allows only one segment. Each segment is at most 63 characters,
  begins and ends with a letter or digit, and may contain ``-``, ``_`` and ``.`` in between. Every valid
  Kubernetes key is a valid Smarter key. Smarter keeps the case of keys, unlike the rest of the manifest, which
  it converts between ``camelCase`` and ``snake_case``.
- **Values** are strings, including multi-line YAML block scalars. Quote values that YAML would read as another
  type, as Kubernetes requires. Smarter is more forgiving: it converts unquoted booleans, numbers and dates to the
  strings that were written, so ``reviewed: true`` is stored as ``"true"``. Lists and maps are rejected. To store
  structured data, write it as a JSON string.
- A key may appear only once. All of a resource's annotations together, keys and values, are limited to 256 KiB.
- The prefix ``smarter.sh``, and its subdomains, belong to the Smarter platform, as ``kubernetes.io`` belongs to
  Kubernetes. Smarter's own manifests use it. Manifests may carry these keys, but use a domain that your
  organization controls for your own.

Older manifests write annotations as a list of one-key maps, ``- acme.com/crm/account-id: A-10042``. Smarter
still accepts that form, and returns annotations as a map.

``apply`` makes a resource's annotations exactly those of its manifest, as ``kubectl apply`` does: keys that the
manifest no longer has are removed. ``smarter describe`` and the ``api/v1/cli/describe/`` endpoint return them.

Smarter stores each annotation as a row of :class:`~smarter.apps.core.annotation.models.Annotation`, so that it can
find resources by their annotations quickly, with an annotation selector. Its syntax is that of
`Kubernetes label selectors <https://kubernetes.io/docs/concepts/overview/working-with-objects/labels/#label-selectors>`__,
one requirement at a time:

=================================  ========================================================
Requirement                        Matches the resources whose annotation
=================================  ========================================================
``acme.com/crm/account-id``        exists, with any value
``!acme.com/crm/account-id``       doesn't exist
``acme.com/crm/account-id=A-1``    has the value ``A-1``
``acme.com/crm/account-id!=A-1``   doesn't exist, or has another value
=================================  ========================================================

The ``api/v1/cli/get/<kind>/`` endpoint takes a selector as its ``annotation`` query parameter, which may be
repeated. Every requirement must match. The web console's list pages and dashboard search take the same
selectors (see :doc:`/smarter-platform/system-administration/tools/smarter-web-console`):

.. code-block:: console

    curl -X POST -H "Authorization: Token $SMARTER_API_KEY" \
      "https://platform.example.com/api/v1/cli/get/LLMClient/?annotation=acme.com/crm/account-id=A-10042&annotation=!acme.com/archived"

Smarter uses annotations to record where its own example resources come from. ``manage.py load_from_github``,
which applies the manifests of a GitHub repository such as
`smarter-sh/stackademy <https://github.com/smarter-sh/stackademy>`__, adds three annotations to each resource, as
Flux and Argo CD do to the Kubernetes objects that they apply from git:

=================================  ===================================================================
Annotation                         Value
=================================  ===================================================================
``smarter.sh/source-repository``   The repository, e.g. ``https://github.com/smarter-sh/stackademy``
``smarter.sh/source-path``         The manifest's file in it, e.g. ``src/frontoffice/llm-clients/stackademy.yaml``
``smarter.sh/source-commit``       The commit that was applied
=================================  ===================================================================

So ``smarter.sh/source-repository=https://github.com/smarter-sh/stackademy`` selects everything that Stackademy
installed, and ``!smarter.sh/source-repository`` selects everything that people created themselves.

Smarter itself never interprets annotation values. That is what makes them safe to extend: an annotation means
whatever the software that reads it decides it means, and no future Smarter release will change that.

Annotations are stored as plain text, and anyone who can describe the resource can read them. Don't put
credentials in annotations. Store them in a :doc:`Secret </smarter-resources/smarter-secret>`, and annotate the
resource with the secret's name if your integration needs to find it.

To act on annotations from your own code, see :doc:`Django Signals and Annotations </smarter-framework/django-signals>`.

Technical Reference
-------------------

The modules and classes below establish the foundation of Smarter's SAM data models.

.. toctree::
   :maxdepth: 1
   :caption: Technical References

   smarter-manifests/example-manifest
   smarter-manifests/example-manifests
   smarter-manifests/stackademy
   smarter-manifests/enum
   smarter-manifests/pydantic-models
   smarter-manifests/parsing
   smarter-manifests/manifest-templates
   smarter-manifests/controller
   smarter-manifests/broker-model
   smarter-manifests/record-locators
   smarter-manifests/error-handling
   smarter-manifests/validation-strategy
   smarter-manifests/sam-apps
