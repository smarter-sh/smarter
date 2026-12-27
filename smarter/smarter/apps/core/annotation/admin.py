"""
The Django admin page of annotations, where the platform's operators inspect and correct them.

An annotation connects a Smarter resource to a record in another system, such as an LLMClient to a customer in a CRM
system. When such a connection is wrong, the cause can be on either side. This page shows what Smarter has stored, for
every account and every kind of resource. For example, an operator can search for ``A-10042`` to see each resource that
is connected to that customer, or filter by the prefix ``acme.com`` to see everything that one integration has written.

:class:`AnnotationAdmin` defines the page. Only superusers can open it, because it spans all accounts. Users change the
annotations of their own resources in a manifest instead, which also calls the annotation handlers. An edit on this
page doesn't.
"""

from smarter.apps.core.account.admin.site import (
    SmarterSuperUserOnlyModelAdmin,
    smarter_restricted_admin_site,
)

from .models import Annotation


class AnnotationAdmin(SmarterSuperUserOnlyModelAdmin):
    """
    The Django admin page that lists every annotation on the platform, whatever kind of resource it belongs to.

    Only superusers can open it, because the list includes the annotations of every account. It can be searched by key
    and value, and filtered by the kind of resource and by the key's prefix, which identifies the integration that owns
    the annotation.

    A change that is made here takes effect immediately for whoever reads the annotation, but doesn't call the
    annotation handlers. Only changes that are made through the resource, such as applying a manifest, do. See
    :mod:`smarter.apps.core.annotation.handlers`.
    """

    list_display = ("key", "value", "content_type", "object_id", "updated_at")
    list_filter = ("content_type", "prefix")
    search_fields = ("key", "value")
    readonly_fields = ("prefix", "created_at", "updated_at")

    def get_readonly_fields(self, request, obj=None):
        """
        Keep an annotation on its resource once it exists.

        Saving a row makes the cached annotations of the resource that it points at stale. Moving
        the row to another resource would leave the first resource's cached annotations unchanged.

        :param request: The admin request.
        :param obj: The annotation being edited, or None when one is being added.
        :returns: The read-only fields, plus ``content_type`` and ``object_id`` for an existing annotation.
        """
        readonly = tuple(super().get_readonly_fields(request, obj))
        if obj is not None:
            readonly += ("content_type", "object_id")
        return readonly


smarter_restricted_admin_site.register(Annotation, AnnotationAdmin)
