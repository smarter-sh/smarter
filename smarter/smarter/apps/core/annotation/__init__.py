"""
The Annotation app: notes that other software attaches to Smarter's resources, as pairs of key and value.

Organizations rarely use Smarter alone. Their CRM, finance, ticketing or learning management systems have records of
their own that correspond to Smarter's resources: the customer for whom an LLMClient was built, the cost center that
pays for it, or the course whose students use it. An annotation records such a connection on the resource itself, e.g.
``acme.com/crm-account-id: A-10042``, without a change to Smarter. Annotations follow those of Kubernetes, so
Kubernetes users already know the rules for their keys and values.

Every resource whose model inherits from :class:`smarter.apps.core.platform.models.MetaDataModel` can have annotations.

**What it provides**

- **Storage**: :mod:`.models` stores one :class:`~smarter.apps.core.annotation.models.Annotation` row per annotation.
- **Rules**: :mod:`.validation` decides which keys and values are valid.
- **Search**: :mod:`.selectors` finds the resources that match a requirement such as
  ``acme.com/crm-account-id=A-10042``.
- **Reactions to changes**: :mod:`.handlers` calls an integration's function when one of its annotations changes, and
  :mod:`.signals` sends a Django signal for every change.
- **Cleanup**: :mod:`.receivers` deletes the annotations of a deleted resource, and keeps the caches current.

**How it works**

1. A user writes the annotation under ``metadata.annotations`` in a manifest, and runs ``smarter apply``.
2. :func:`~smarter.apps.core.annotation.validation.normalize_annotations` validates it, and when the resource is saved,
   :meth:`~smarter.apps.core.annotation.models.AnnotationQuerySet.sync` makes the stored rows match the manifest.
3. Once the transaction commits, the handler that is registered for ``acme.com`` receives the change, and can, for
   example, update the customer's record in the CRM system.
4. Later, anyone can find every resource of that customer with the ``annotation`` parameter of ``smarter get``'s API, or
   in the web console's search.
"""
