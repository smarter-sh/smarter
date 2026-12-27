"""
The Django signal that is sent when the annotations of a resource change.

An annotation connects a resource to a record in another system, so a change to it can matter to software that Smarter
knows nothing about. The signal lets such software react without a change to Smarter. For example, an audit could record
when an LLMClient was connected to a different customer.

:data:`annotations_changed` is sent once per saved or deleted resource, with every change to its annotations, whichever
software they belong to. :func:`smarter.apps.core.annotation.handlers.dispatch_annotation_changes` sends it, after the
transaction commits, so a receiver never learns of a change that was rolled back.

An integration that is interested only in its own keys should register an annotation handler instead, which is called
only for those. See :mod:`smarter.apps.core.annotation.handlers`.
"""

from django.dispatch import Signal

annotations_changed = Signal()
"""
Sent when annotations of a resource were added, changed or removed, once the transaction commits.

It is sent once per resource, with all of its changes. An exception in a receiver is logged, and doesn't stop the
others.

**Arguments:**

- ``sender``: the resource's model class.
- ``instance``: the resource.
- ``object_id``: the resource's primary key, which survives the resource's deletion.
- ``changes``: a list of :class:`smarter.apps.core.annotation.contract.AnnotationChange`.
- ``resource_deleted``: True when the annotations were removed because the resource was deleted.

For the changes to one integration's keys only, register a handler with
:func:`smarter.apps.core.annotation.handlers.annotation_handler` instead.
"""

__all__ = ["annotations_changed"]
